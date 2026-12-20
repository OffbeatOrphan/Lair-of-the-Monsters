package exam

import (
	"context"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
)

const (
	race500Body         = `{"error":{"code":"INTERNAL_SERVER_ERROR","details":"","message":"NZB processing failed"},"success":false}`
	truncatedRAR500Body = `{"error":{"code":"INTERNAL_SERVER_ERROR","details":"","message":"RAR archive \"Film.part001.rar\" is truncated"},"success":false}`
	readyStreamBody     = `{"streams":[{"url":"http://127.0.0.1:8080/api/files/stream?path=%2Fcomplete%2Fcodename-kaiju%2FFilm%2FFilm.mkv&download_key=abc"}],"_queue_item_id":42,"_queue_status":"streamable","_cached":false}`
)

func TestSubmitNZBRetryOnUploadRace(t *testing.T) {
	t.Run("retries once on HTTP 500 NZB processing failed and succeeds", func(t *testing.T) {
		var attempts atomic.Int32
		srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.URL.Path != "/api/nzb/streams" {
				t.Errorf("unexpected path %s", r.URL.Path)
			}
			w.Header().Set("Content-Type", "application/json")
			if attempts.Add(1) == 1 {
				w.WriteHeader(http.StatusInternalServerError)
				_, _ = w.Write([]byte(race500Body))
				return
			}
			w.WriteHeader(http.StatusOK)
			_, _ = w.Write([]byte(readyStreamBody))
		}))
		defer srv.Close()

		am := &AltMount{BaseURL: srv.URL, apiKey: "test-key", http: srv.Client()}
		res, err := am.SubmitNZB(context.Background(), []byte("<nzb/>"), "Film.2026.nzb", 10, 0, 0)
		if err != nil {
			t.Fatalf("SubmitNZB failed: %v", err)
		}
		if got := attempts.Load(); got != 2 {
			t.Fatalf("attempts = %d, want 2", got)
		}
		if res.StatusCode != http.StatusOK || res.QueueID != "42" || res.VideoPath != "/complete/codename-kaiju/Film/Film.mkv" {
			t.Fatalf("unexpected SubmitResult: %+v", res)
		}
	})

	t.Run("returns 500 after one retry when both attempts fail with NZB processing failed", func(t *testing.T) {
		var attempts atomic.Int32
		srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			attempts.Add(1)
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(http.StatusInternalServerError)
			_, _ = w.Write([]byte(race500Body))
		}))
		defer srv.Close()

		am := &AltMount{BaseURL: srv.URL, apiKey: "test-key", http: srv.Client()}
		res, err := am.SubmitNZB(context.Background(), []byte("<nzb/>"), "Film.2026.nzb", 10, 0, 0)
		if err != nil {
			t.Fatalf("SubmitNZB returned transport error: %v", err)
		}
		if got := attempts.Load(); got != 2 {
			t.Fatalf("attempts = %d, want 2", got)
		}
		if res.StatusCode != http.StatusInternalServerError {
			t.Fatalf("StatusCode = %d, want 500", res.StatusCode)
		}
	})

	t.Run("does not retry HTTP 500 with truncated RAR error", func(t *testing.T) {
		var attempts atomic.Int32
		srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			attempts.Add(1)
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(http.StatusInternalServerError)
			_, _ = w.Write([]byte(truncatedRAR500Body))
		}))
		defer srv.Close()

		am := &AltMount{BaseURL: srv.URL, apiKey: "test-key", http: srv.Client()}
		res, err := am.SubmitNZB(context.Background(), []byte("<nzb/>"), "Film.2026.nzb", 10, 0, 0)
		if err != nil {
			t.Fatalf("SubmitNZB returned transport error: %v", err)
		}
		if got := attempts.Load(); got != 1 {
			t.Fatalf("attempts = %d, want 1", got)
		}
		if res.StatusCode != http.StatusInternalServerError {
			t.Fatalf("StatusCode = %d, want 500", res.StatusCode)
		}
	})
}
