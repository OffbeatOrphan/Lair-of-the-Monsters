//go:build exam

package exam

import (
	"context"
	"os"
	"os/exec"
	"path/filepath"
	"sync"
	"testing"
	"time"

	"kaiju/distributor/exam/films"
	"kaiju/distributor/internal/api"
	"kaiju/distributor/internal/nntp"
	"kaiju/distributor/internal/settings"
)

const (
	examPlan     = 12
	providerUser = "exam-provider"
	providerPass = "exam-provider-pass"
	altmountUser = "exam-altmount"
	altmountPass = "exam-altmount-pass"
	kaijuUser    = "exam-kaiju"
	kaijuPass    = "exam-kaiju-pass"
)

func buildBinaries(t *testing.T) (distBin, provBin string) {
	t.Helper()
	distBin = os.Getenv("DISTRIBUTOR_BIN")
	provBin = os.Getenv("FAKEPROVIDER_BIN")
	binDir := t.TempDir()
	modRoot := filepath.Clean("..")

	if distBin == "" {
		distBin = filepath.Join(binDir, "kaiju-distributor")
		cmd := exec.Command("go", "build", "-o", distBin, "./cmd/kaiju-distributor")
		cmd.Dir = modRoot
		if out, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("build kaiju-distributor: %v\n%s", err, string(out))
		}
	}
	if provBin == "" {
		provBin = filepath.Join(binDir, "fakeprovider")
		cmd := exec.Command("go", "build", "-o", provBin, "./cmd/fakeprovider")
		cmd.Dir = modRoot
		if out, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("build fakeprovider: %v\n%s", err, string(out))
		}
	}
	return distBin, provBin
}

func makeConfig(provHost string, provPort int, set settings.Settings) api.Config {
	return api.Config{
		Provider: nntp.Provider{
			Host:     provHost,
			Port:     provPort,
			Username: providerUser,
			Password: providerPass,
		},
		Plan:     examPlan,
		Settings: set,
		Backends: map[string]api.Login{
			"altmount": {Username: altmountUser, Password: altmountPass},
			"kaiju":    {Username: kaijuUser, Password: kaijuPass},
		},
	}
}

func mustBuildRelease(t *testing.T, spec films.Spec) *films.Release {
	t.Helper()
	rel, err := films.Build(spec)
	if err != nil {
		t.Fatalf("build release %s (%s): %v", spec.Name, spec.Kind, err)
	}
	return rel
}

func TestExam(t *testing.T) {
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Minute)
	defer cancel()

	distBin, provBin := buildBinaries(t)

	image, err := altmountImageFromCompose(repoComposePath())
	if err != nil {
		t.Fatalf("read AltMount image from docker-compose.yml: %v", err)
	}
	t.Logf("pinned AltMount image: %s", image)

	am, err := StartAltMount(ctx, image)
	if err != nil {
		t.Fatalf("start AltMount: %v", err)
	}
	defer am.Stop()

	// Build all non-fault releases up front and populate the main fakeprovider folder.
	kindReleases := []struct {
		label   string
		rel     *films.Release
		season  int
		episode int
		mediaIx int
	}{
		{
			label: "plain_mkv",
			rel: mustBuildRelease(t, films.Spec{
				Kind: films.KindPlainMKV, Name: "Copper.Sky.2026.1080p",
				Seed: 1001, MediaSize: 2_000_000, PieceSize: 128_000,
			}),
		},
		{
			label: "rar5_even",
			rel: mustBuildRelease(t, films.Spec{
				Kind: films.KindRAR5Even, Name: "Iron.Harbor.2026.1080p",
				Seed: 1002, MediaSize: 2_400_000, NumVolumes: 4, PieceSize: 128_000,
			}),
		},
		{
			label: "rar5_odd",
			rel: mustBuildRelease(t, films.Spec{
				Kind: films.KindRAR5Odd, Name: "Salt.Clock.2026.1080p",
				Seed: 1003, MediaSize: 2_111_117, NumVolumes: 4, PieceSize: 99_991,
			}),
		},
		{
			label: "rar4",
			rel: mustBuildRelease(t, films.Spec{
				Kind: films.KindRAR4, Name: "Velvet.Rail.2026.1080p",
				Seed: 1004, MediaSize: 2_200_000, NumVolumes: 3, PieceSize: 128_000,
			}),
		},
		{
			label: "7z_plain",
			rel: mustBuildRelease(t, films.Spec{
				Kind: films.Kind7zPlain, Name: "Quiet.Kiln.2026.1080p",
				Seed: 1005, MediaSize: 1_600_000, NumVolumes: 1, PieceSize: 128_000,
			}),
		},
		{
			label: "7z_password",
			rel: mustBuildRelease(t, films.Spec{
				Kind: films.Kind7zPassword, Name: "Amber.Bridge.2026.1080p",
				Seed: 1006, MediaSize: 1_600_000, NumVolumes: 1, PieceSize: 128_000, Password: "exam-secret-7z",
			}),
		},
		{
			label: "rar5_season_pack",
			rel: mustBuildRelease(t, films.Spec{
				Kind: films.KindRAR5SeasonPack, Name: "Glass.Lantern.S01.1080p",
				Seed: 1007, MediaSize: 1_000_000, NumVolumes: 4, PieceSize: 128_000, EpisodeCount: 3,
			}),
			season:  1,
			episode: 2,
			mediaIx: 1,
		},
	}

	extrasRel := mustBuildRelease(t, films.Spec{
		Kind: films.KindRAR5Extras, Name: "Paper.Anchor.2026.1080p",
		Seed: 1010, MediaSize: 2_000_000, NumVolumes: 4, PieceSize: 100_000,
	})

	// Missing-piece release: >300 pieces so the missing piece sits past initial pieces, triggering refusal.
	missingRel := mustBuildRelease(t, films.Spec{
		Kind: films.KindRAR5Odd, Name: "Broken.Compass.2026.1080p",
		Seed: 1011, MediaSize: 3_600_000, NumVolumes: 6, PieceSize: 8_000,
		MissingIndices: []int{317},
	})

	twoFilmA := mustBuildRelease(t, films.Spec{
		Kind: films.KindPlainMKV, Name: "North.Pier.2026.1080p",
		Seed: 1020, MediaSize: 4_000_000, PieceSize: 128_000,
	})
	twoFilmB := mustBuildRelease(t, films.Spec{
		Kind: films.KindRAR5Even, Name: "South.Pier.2026.1080p",
		Seed: 1021, MediaSize: 4_000_000, NumVolumes: 4, PieceSize: 128_000,
	})
	skipFilm := mustBuildRelease(t, films.Spec{
		Kind: films.KindRAR5Odd, Name: "Cedar.Watch.2026.1080p",
		Seed: 1022, MediaSize: 4_000_000, NumVolumes: 4, PieceSize: 128_000,
	})

	mainFilmsDir := t.TempDir()
	allMain := []*films.Release{extrasRel, missingRel, twoFilmA, twoFilmB, skipFilm}
	for _, kr := range kindReleases {
		allMain = append(allMain, kr.rel)
	}
	for _, rel := range allMain {
		if err := rel.WriteFilms(mainFilmsDir); err != nil {
			t.Fatalf("write films for %s: %v", rel.Name, err)
		}
	}

	mainProv, err := StartFakeProvider(ctx, provBin, mainFilmsDir, providerUser, providerPass, nil)
	if err != nil {
		t.Fatalf("start main fakeprovider: %v", err)
	}
	defer mainProv.Stop()

	sockDir := t.TempDir()
	dist, err := StartDistributor(ctx, distBin, filepath.Join(sockDir, "distributor.sock"), am.HostGateway)
	if err != nil {
		t.Fatalf("start kaiju-distributor: %v", err)
	}
	defer dist.Stop()

	defaultSet := settings.Default()
	if err := dist.Configure(ctx, makeConfig(mainProv.Host, mainProv.Port, defaultSet)); err != nil {
		t.Fatalf("configure distributor: %v", err)
	}
	_, altShare := defaultSet.Split(examPlan)
	if err := am.Configure(ctx, am.HostGateway, dist.AltMountPort, altmountUser, altmountPass, max(4, altShare)); err != nil {
		t.Fatalf("configure AltMount: %v", err)
	}

	dr := &Driver{Distributor: dist, AltMount: am}

	// 1. Each kind of release plays byte-for-byte (start, end, 50 random places, every volume edge).
	t.Run("ReleaseKinds", func(t *testing.T) {
		for i, kr := range kindReleases {
			t.Run(kr.label, func(t *testing.T) {
				prep, err := dr.Prepare(ctx, kr.rel, PrepareOptions{
					Season:  kr.season,
					Episode: kr.episode,
				})
				if err != nil {
					t.Fatalf("prepare %s: %v", kr.label, err)
				}
				if prep.Outcome != api.EventGate || !prep.AltMountReady {
					t.Fatalf("prepare %s did not open gate: %+v", kr.label, prep)
				}
				defer func() {
					_ = dist.SetPlaying(ctx, prep.CopyID, false)
					_ = dist.Forget(ctx, prep.CopyID)
					am.CleanupQueue(ctx, prep.QueueID)
				}()

				if err := dist.SetPlaying(ctx, prep.CopyID, true); err != nil {
					t.Fatalf("set playing: %v", err)
				}
				media := kr.rel.Media[kr.mediaIx]
				dr.VerifyRanges(ctx, t, media, prep.VideoPath, uint64(2000+i))
				mbps, err := dr.StreamSequential(ctx, media, prep.VideoPath)
				if err != nil {
					t.Fatalf("sequential stream %s: %v", kr.label, err)
				}
				t.Logf("%s: upload->ready=%v, stream=%.2f MB/s (size=%d B, volume_edges=%d)",
					kr.label, prep.UploadToReady.Round(time.Millisecond), mbps, media.Size, len(media.VolumeEdges))
			})
		}
	})

	// 2. Pieces listed past a file's end.
	t.Run("ExtrasPastEnd", func(t *testing.T) {
		prep, err := dr.Prepare(ctx, extrasRel, PrepareOptions{})
		if err != nil {
			t.Fatalf("prepare extras release: %v", err)
		}
		if prep.Outcome != api.EventGate || !prep.AltMountReady {
			t.Fatalf("extras release did not open gate: %+v", prep)
		}
		defer func() {
			_ = dist.SetPlaying(ctx, prep.CopyID, false)
			_ = dist.Forget(ctx, prep.CopyID)
			am.CleanupQueue(ctx, prep.QueueID)
		}()

		if err := dist.SetPlaying(ctx, prep.CopyID, true); err != nil {
			t.Fatalf("set playing: %v", err)
		}
		media := extrasRel.Media[0]
		dr.VerifyRanges(ctx, t, media, prep.VideoPath, 3001)
		mbps, err := dr.StreamSequential(ctx, media, prep.VideoPath)
		if err != nil {
			t.Fatalf("sequential stream extras release: %v", err)
		}
		t.Logf("extras_past_end: upload->ready=%v, stream=%.2f MB/s (extras=%d)",
			prep.UploadToReady.Round(time.Millisecond), mbps, len(extrasRel.Extras))
	})

	// 3. One missing piece: never played and AltMount lets go of it within 2 s of the refusal.
	t.Run("MissingPiece", func(t *testing.T) {
		prep, err := dr.Prepare(ctx, missingRel, PrepareOptions{})
		if err != nil {
			t.Fatalf("prepare missing-piece release: %v", err)
		}
		defer func() {
			_ = dist.Forget(ctx, prep.CopyID)
			am.CleanupQueue(ctx, prep.QueueID)
		}()
		if prep.Outcome != api.EventBad {
			t.Fatalf("expected bad outcome for missing piece, got %+v", prep)
		}
		if prep.AltMountReady {
			t.Fatalf("missing-piece release must never become playable")
		}
		if prep.SentToAltMount {
			t.Logf("missing_piece: refused after send; AltMount let go in %v", prep.ReleaseAfterRefusal.Round(time.Millisecond))
			if prep.ReleaseAfterRefusal > 2*time.Second {
				t.Fatalf("AltMount took %v (>2s) to let go after refusal", prep.ReleaseAfterRefusal)
			}
			return
		}

		// Gate caught the missing piece before send; also prove AltMount lets go within 2 s of a live refusal.
		refusalRel := mustBuildRelease(t, films.Spec{
			Kind: films.KindRAR5Odd, Name: "Refused.Midflight.2026.1080p",
			Seed: 1012, MediaSize: 1_200_000, NumVolumes: 4, PieceSize: 64_000,
		})
		refusalDir := t.TempDir()
		if err := refusalRel.WriteFilms(refusalDir); err != nil {
			t.Fatalf("write refusal release: %v", err)
		}
		delays := make(map[string]float64, len(refusalRel.FirstPieces))
		for _, fp := range refusalRel.FirstPieces {
			delays[fp] = 1.0
		}
		slowProv, err := StartFakeProvider(ctx, provBin, refusalDir, providerUser, providerPass, &ProviderFaults{
			PerArticleDelaySec: delays,
		})
		if err != nil {
			t.Fatalf("start slow fakeprovider: %v", err)
		}
		defer func() {
			if st, serr := slowProv.Stats(ctx); serr == nil && st.PeakConnections > examPlan {
				t.Errorf("refusal fakeprovider peak connections %d > plan %d", st.PeakConnections, examPlan)
			}
			slowProv.Stop()
			_ = dist.Configure(ctx, makeConfig(mainProv.Host, mainProv.Port, defaultSet))
		}()

		if err := dist.Configure(ctx, makeConfig(slowProv.Host, slowProv.Port, defaultSet)); err != nil {
			t.Fatalf("reconfigure distributor for refusal test: %v", err)
		}
		copyID := "refuse-live-" + randHex(4)
		checkCtx, checkCancel := context.WithCancel(ctx)
		checkStream, err := dist.StartCheck(checkCtx, api.CopyCheck{
			ID:          copyID,
			Backend:     "altmount",
			Pieces:      refusalRel.Pieces,
			FirstPieces: refusalRel.FirstPieces,
			Episodes:    1,
		})
		if err != nil {
			checkCancel()
			t.Fatalf("start check for refusal test: %v", err)
		}
		defer func() {
			checkCancel()
			_ = checkStream.Close()
			_ = dist.Forget(ctx, copyID)
		}()

		// Wait until send fires, then upload to AltMount and refuse as soon as AltMount starts reading.
		for {
			ev, err := checkStream.Next()
			if err != nil {
				t.Fatalf("check stream before send: %v", err)
			}
			if ev.Type == api.EventSend {
				break
			}
		}

		beforeQ, _ := am.ListQueue(ctx)
		beforeCount := len(beforeQ)

		subCh := make(chan SubmitResult, 1)
		subErrCh := make(chan error, 1)
		go func() {
			sub, serr := am.SubmitNZB(ctx, refusalRel.NZB, uniqueUploadName(refusalRel, copyID), 30, 0, 0)
			if serr != nil {
				subErrCh <- serr
				return
			}
			subCh <- sub
		}()

		// Wait until AltMount queues the upload (or starts reading from provider) before refusing.
		waitCtx, waitCancel := context.WithTimeout(ctx, 10*time.Second)
		tick := time.NewTicker(20 * time.Millisecond)
		for {
			q, qerr := am.ListQueue(waitCtx)
			if qerr == nil && len(q) > beforeCount {
				break
			}
			select {
			case <-waitCtx.Done():
				tick.Stop()
				waitCancel()
				t.Fatalf("AltMount never queued upload before refusal timeout")
			case <-tick.C:
			}
		}
		tick.Stop()
		waitCancel()

		refuseAt := time.Now()
		if err := dist.Refuse(ctx, copyID); err != nil {
			t.Fatalf("refuse copy: %v", err)
		}

		select {
		case serr := <-subErrCh:
			t.Fatalf("AltMount submit error after refusal: %v", serr)
		case sub := <-subCh:
			elapsed := time.Since(refuseAt)
			am.CleanupQueue(ctx, sub.QueueID)
			t.Logf("missing_piece: live refusal -> AltMount let go in %v (HTTP %d)",
				elapsed.Round(time.Millisecond), sub.StatusCode)
			if sub.StatusCode == 200 && sub.VideoPath != "" {
				t.Fatalf("refused copy must not become playable")
			}
			if elapsed > 2*time.Second {
				t.Fatalf("AltMount took %v (>2s) to let go after refusal", elapsed)
			}
		case <-time.After(10 * time.Second):
			t.Fatalf("AltMount did not release refused copy within 10s")
		}
	})

	// 4. Late pieces (delayed past AltMount's 2 s attempt window).
	t.Run("LatePieces", func(t *testing.T) {
		lateRel := mustBuildRelease(t, films.Spec{
			Kind: films.KindPlainMKV, Name: "Late.Tide.2026.1080p",
			Seed: 1030, MediaSize: 2_000_000, PieceSize: 128_000,
		})
		lateDir := t.TempDir()
		if err := lateRel.WriteFilms(lateDir); err != nil {
			t.Fatalf("write late release: %v", err)
		}
		lateA := lateRel.Pieces[4]
		lateB := lateRel.Pieces[10]
		lateProv, err := StartFakeProvider(ctx, provBin, lateDir, providerUser, providerPass, &ProviderFaults{
			PerArticleDelaySec: map[string]float64{
				lateA: 2.4,
				lateB: 2.4,
			},
		})
		if err != nil {
			t.Fatalf("start late fakeprovider: %v", err)
		}
		defer func() {
			if st, serr := lateProv.Stats(ctx); serr == nil && st.PeakConnections > examPlan {
				t.Errorf("late fakeprovider peak connections %d > plan %d", st.PeakConnections, examPlan)
			}
			lateProv.Stop()
			_ = dist.Configure(ctx, makeConfig(mainProv.Host, mainProv.Port, defaultSet))
		}()

		if err := dist.Configure(ctx, makeConfig(lateProv.Host, lateProv.Port, defaultSet)); err != nil {
			t.Fatalf("reconfigure distributor for late pieces: %v", err)
		}

		prep, err := dr.Prepare(ctx, lateRel, PrepareOptions{})
		if err != nil {
			t.Fatalf("prepare late release: %v", err)
		}
		if prep.Outcome != api.EventGate || !prep.AltMountReady {
			t.Fatalf("late release did not open gate: %+v", prep)
		}
		defer func() {
			_ = dist.SetPlaying(ctx, prep.CopyID, false)
			_ = dist.Forget(ctx, prep.CopyID)
			am.CleanupQueue(ctx, prep.QueueID)
		}()

		if err := dist.SetPlaying(ctx, prep.CopyID, true); err != nil {
			t.Fatalf("set playing: %v", err)
		}
		media := lateRel.Media[0]
		mbps, err := dr.StreamSequential(ctx, media, prep.VideoPath)
		if err != nil {
			t.Fatalf("sequential stream late release: %v", err)
		}
		dr.VerifyRanges(ctx, t, media, prep.VideoPath, 4001)
		t.Logf("late_pieces: upload->ready=%v, stream=%.2f MB/s",
			prep.UploadToReady.Round(time.Millisecond), mbps)
	})

	// 5. A provider connection dropped in the middle of a film.
	t.Run("DroppedConnectionMidFilm", func(t *testing.T) {
		dropRel := mustBuildRelease(t, films.Spec{
			Kind: films.KindPlainMKV, Name: "Split.Cable.2026.1080p",
			Seed: 1031, MediaSize: 3_000_000, PieceSize: 128_000,
		})
		dropDir := t.TempDir()
		if err := dropRel.WriteFilms(dropDir); err != nil {
			t.Fatalf("write drop release: %v", err)
		}
		dropPiece := dropRel.Pieces[len(dropRel.Pieces)/2]
		dropProv, err := StartFakeProvider(ctx, provBin, dropDir, providerUser, providerPass, &ProviderFaults{
			DisconnectMidBody: map[string]int{dropPiece: 32_768},
		})
		if err != nil {
			t.Fatalf("start drop fakeprovider: %v", err)
		}
		defer func() {
			if st, serr := dropProv.Stats(ctx); serr == nil && st.PeakConnections > examPlan {
				t.Errorf("drop fakeprovider peak connections %d > plan %d", st.PeakConnections, examPlan)
			}
			dropProv.Stop()
			_ = dist.Configure(ctx, makeConfig(mainProv.Host, mainProv.Port, defaultSet))
		}()

		if err := dist.Configure(ctx, makeConfig(dropProv.Host, dropProv.Port, defaultSet)); err != nil {
			t.Fatalf("reconfigure distributor for mid-film drop: %v", err)
		}

		prep, err := dr.Prepare(ctx, dropRel, PrepareOptions{})
		if err != nil {
			t.Fatalf("prepare drop release: %v", err)
		}
		if prep.Outcome != api.EventGate || !prep.AltMountReady {
			t.Fatalf("drop release did not open gate: %+v", prep)
		}
		defer func() {
			_ = dist.SetPlaying(ctx, prep.CopyID, false)
			_ = dist.Forget(ctx, prep.CopyID)
			am.CleanupQueue(ctx, prep.QueueID)
		}()

		if err := dist.SetPlaying(ctx, prep.CopyID, true); err != nil {
			t.Fatalf("set playing: %v", err)
		}
		media := dropRel.Media[0]
		mbps, err := dr.StreamSequential(ctx, media, prep.VideoPath)
		if err != nil {
			t.Fatalf("sequential stream after mid-body drop: %v", err)
		}
		dr.VerifyRanges(ctx, t, media, prep.VideoPath, 5001)

		st, err := dropProv.Stats(ctx)
		if err != nil {
			t.Fatalf("read drop fakeprovider stats: %v", err)
		}
		if len(st.BodyCounts) > 0 && st.BodyCounts[dropPiece] < 2 {
			t.Fatalf("expected retry on dropped piece %s, saw %d BODY requests", dropPiece, st.BodyCounts[dropPiece])
		}
		t.Logf("dropped_mid_film: upload->ready=%v, stream=%.2f MB/s, piece_bodies=%d",
			prep.UploadToReady.Round(time.Millisecond), mbps, st.BodyCounts[dropPiece])
	})

	// 6. Two films at once.
	t.Run("TwoFilmsAtOnce", func(t *testing.T) {
		prepA, err := dr.Prepare(ctx, twoFilmA, PrepareOptions{})
		if err != nil || prepA.Outcome != api.EventGate {
			t.Fatalf("prepare film A: %v (%+v)", err, prepA)
		}
		defer func() {
			_ = dist.SetPlaying(ctx, prepA.CopyID, false)
			_ = dist.Forget(ctx, prepA.CopyID)
			am.CleanupQueue(ctx, prepA.QueueID)
		}()

		prepB, err := dr.Prepare(ctx, twoFilmB, PrepareOptions{})
		if err != nil || prepB.Outcome != api.EventGate {
			t.Fatalf("prepare film B: %v (%+v)", err, prepB)
		}
		defer func() {
			_ = dist.SetPlaying(ctx, prepB.CopyID, false)
			_ = dist.Forget(ctx, prepB.CopyID)
			am.CleanupQueue(ctx, prepB.QueueID)
		}()

		if err := dist.SetPlaying(ctx, prepA.CopyID, true); err != nil {
			t.Fatalf("set playing A: %v", err)
		}
		if err := dist.SetPlaying(ctx, prepB.CopyID, true); err != nil {
			t.Fatalf("set playing B: %v", err)
		}

		var wg sync.WaitGroup
		var mbpsA, mbpsB float64
		var errA, errB error
		wg.Add(2)
		go func() {
			defer wg.Done()
			mbpsA, errA = dr.StreamSequential(ctx, twoFilmA.Media[0], prepA.VideoPath)
		}()
		go func() {
			defer wg.Done()
			mbpsB, errB = dr.StreamSequential(ctx, twoFilmB.Media[0], prepB.VideoPath)
		}()
		wg.Wait()
		if errA != nil {
			t.Fatalf("concurrent film A failed: %v", errA)
		}
		if errB != nil {
			t.Fatalf("concurrent film B failed: %v", errB)
		}
		t.Logf("two_films_at_once: A(upload->ready=%v, %.2f MB/s) B(upload->ready=%v, %.2f MB/s)",
			prepA.UploadToReady.Round(time.Millisecond), mbpsA,
			prepB.UploadToReady.Round(time.Millisecond), mbpsB)
	})

	// 7. Skipping around (start, end, every volume edge, and 50 random jumps).
	t.Run("SkippingAround", func(t *testing.T) {
		prep, err := dr.Prepare(ctx, skipFilm, PrepareOptions{})
		if err != nil || prep.Outcome != api.EventGate {
			t.Fatalf("prepare skip film: %v (%+v)", err, prep)
		}
		defer func() {
			_ = dist.SetPlaying(ctx, prep.CopyID, false)
			_ = dist.Forget(ctx, prep.CopyID)
			am.CleanupQueue(ctx, prep.QueueID)
		}()
		if err := dist.SetPlaying(ctx, prep.CopyID, true); err != nil {
			t.Fatalf("set playing: %v", err)
		}

		t0 := time.Now()
		media := skipFilm.Media[0]
		dr.VerifyRanges(ctx, t, media, prep.VideoPath, 7001)
		t.Logf("skipping_around: upload->ready=%v, 50+ random/edge seeks verified in %v",
			prep.UploadToReady.Round(time.Millisecond), time.Since(t0).Round(time.Millisecond))
	})

	// 8. Final invariant: plan never passed at the provider.
	provStats, err := mainProv.Stats(ctx)
	if err != nil {
		t.Fatalf("read main fakeprovider stats: %v", err)
	}
	if provStats.PeakConnections == 0 {
		t.Fatalf("main fakeprovider saw 0 connections; exam did not reach provider")
	}
	if provStats.PeakConnections > examPlan {
		t.Fatalf("provider peak connections %d exceeded plan %d", provStats.PeakConnections, examPlan)
	}
	health, err := dist.Health(ctx)
	if err != nil {
		t.Fatalf("read distributor health: %v", err)
	}
	if health.Pool.Peak > examPlan {
		t.Fatalf("distributor reported peak connections %d > plan %d", health.Pool.Peak, examPlan)
	}
	t.Logf("provider plan invariant OK: provider_peak=%d, distributor_peak=%d, plan=%d (total_stats=%d, total_bodies=%d)",
		provStats.PeakConnections, health.Pool.Peak, examPlan, provStats.TotalStats, provStats.TotalBodies)

	// 9. Final invariant: AltMount is never seen to drop its server in its log.
	if err := am.AssertNeverDroppedServer(ctx); err != nil {
		t.Fatalf("%v", err)
	}
}
