// The addresses of the questions page, with the Biomes Codename: Kaiju keeps: each loads what is saved, saves the
// answers, and asks before they are left unsaved. Answers on the way to the last question live in the browser's history
// entry, so a reload goes on with them.
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { Link, Navigate, useLocation, useNavigate, useParams, useSearchParams } from 'react-router';
import { CircleX } from 'lucide-react';
import { useAuth } from '@/auth/auth';
import { SignInPage } from '@/auth/SignIn';
import { notSetUp, type BiomeDraft, type BiomePicks } from '@/biome';
import { PlanPanel } from '@/biome/PlanPanel';
import { QuestionsPage } from '@/biome/QuestionsPage';
import { useLeaveQuestion } from '@/biome/useLeaveQuestion';
import { PageHead } from '@/components/layout';
import { addProfile, deleteProfile, loadProfiles, savePicks, type Profile } from '@/pages/results/profiles';

const plan = (answers: BiomeDraft) => <PlanPanel answers={answers} />;

function Failed({ children }: { children: ReactNode }) {
  return (
    <div className="flex flex-col gap-6">
      <PageHead title="Your Biome" />
      <p className="m-0 inline-flex items-start gap-1.5 font-medium text-danger" role="alert">
        <CircleX aria-hidden size={16} strokeWidth={2.25} className="mt-[3px] shrink-0" />
        <span>{children}</span>
      </p>
    </div>
  );
}

const Loading = () => <p className="m-0 text-text-muted" role="status">Loading your Biome…</p>;

/** The page once the viewer is signed in; until then, what is needed first. */
function SignedIn({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  if (status === 'authenticated') return children;
  if (status === 'loading') return <Loading />;
  if (status === 'setup_required') return <Navigate to="/setup/login" replace />;
  if (status === 'unreachable') return <Failed>Codename: Kaiju didn’t answer. Check it is running, then reload the page.</Failed>;
  return <SignInPage />;
}

/** One saved Biome, by its key or `default`, for `children` to show and to put its saved self back. */
function Saved({ id, children }: { id: string; children: (biome: Profile, saved: (now: Profile) => void) => ReactNode }) {
  const [load, setLoad] = useState<{ biome?: Profile; error?: string } | null>(null);
  useEffect(() => {
    let live = true;
    setLoad(null);
    loadProfiles().then(
      (all) => live && setLoad({ biome: all.find((p) => (id === 'default' ? p.default : p.key === id)) }),
      (e: unknown) => live && setLoad({ error: (e as Error).message }),
    );
    return () => {
      live = false;
    };
  }, [id]);
  if (!load) return <Loading />;
  if (load.error) return <Failed>Your Biome could not be loaded: {load.error} Reload the page to try again.</Failed>;
  if (!load.biome) {
    return (
      <div className="flex flex-col gap-6">
        <PageHead title="No such Biome" sub="It may have been deleted, or its install link replaced." />
        <p className="m-0">
          <Link to="/results" className="font-medium text-accent-text underline decoration-1 underline-offset-[3px] hover:decoration-2">
            See your Biomes
          </Link>
        </p>
      </div>
    );
  }
  return children(load.biome, (biome) => setLoad({ biome }));
}

/** The answers so far, kept in the history entry, and the question before they are left behind. */
function useAnswering(name: string) {
  const navigate = useNavigate();
  const { pathname, search, state } = useLocation();
  const draft = (state as { draft?: BiomeDraft } | null)?.draft;
  const { question, leaveFreely } = useLeaveQuestion({ unsaved: !!draft, why: `Your answers for ${name} aren’t saved yet. They are saved after the last question.` });
  return {
    draft,
    keep: (next: BiomeDraft) => void navigate(pathname + search, { replace: true, state: { draft: next } }),
    question,
    /** Goes on to `to`, in this page's place: Back doesn't come to the finished questions again. */
    goOn: (to: string) => {
      leaveFreely();
      void navigate(to, { replace: true });
    },
  };
}

/** /setup/biome: the first Biome, in the first set-up. */
export const SetUpBiomeStep = () => <SignedIn><Saved id="default">{(biome) => <SetUp biome={biome} />}</Saved></SignedIn>;

function SetUp({ biome }: { biome: Profile }) {
  const { draft, keep, question, goOn } = useAnswering(biome.name);
  return (
    <>
      <QuestionsPage
        mode="setup"
        name={biome.name}
        initial={draft ?? biome.picks ?? notSetUp()}
        rail={plan}
        onDraft={keep}
        onComplete={async (picks) => {
          await savePicks(biome.key, picks);
          goOn('/biomes/default');
        }}
      />
      {question}
    </>
  );
}

/** /biomes/new?name=…: another Biome, made only once its last question is answered. */
export const AddBiomePage = () => <SignedIn><Add /></SignedIn>;

function Add() {
  const typed = useSearchParams()[0].get('name')?.trim() || undefined;
  const name = typed ?? 'your Biome';
  const { draft, keep, question, goOn } = useAnswering(name);
  /** Made, but its answers were refused and it could not be taken away again: the next try goes on with it. */
  const made = useRef<string>(undefined);
  const add = async (picks: BiomePicks) => {
    const key = (made.current ??= (await addProfile(typed)).key);
    try {
      await savePicks(key, picks);
    } catch (e) {
      await deleteProfile(key).then(() => { made.current = undefined; }, () => {});
      throw e;
    }
    goOn(`/biomes/${encodeURIComponent(key)}`);
  };
  return (
    <>
      <QuestionsPage mode="add" name={name} initial={draft ?? notSetUp()} rail={plan} onDraft={keep} onComplete={add} onCancel={() => goOn('/results')} />
      {question}
    </>
  );
}

/** /biomes/:id: a Biome's answers, each to change by itself; one that has none yet is asked from the start. */
export function BiomePage() {
  const id = useParams().id!;
  return (
    <SignedIn>
      <Saved key={id} id={id}>
        {(biome, saved) => (biome.picks ? <Edit biome={biome} picks={biome.picks} /> : <Ask biome={biome} saved={saved} />)}
      </Saved>
    </SignedIn>
  );
}

function Ask({ biome, saved }: { biome: Profile; saved: (now: Profile) => void }) {
  const { draft, keep, question } = useAnswering(biome.name);
  return (
    <>
      <QuestionsPage
        mode="add"
        name={biome.name}
        initial={draft ?? notSetUp()}
        rail={plan}
        onDraft={keep}
        onComplete={async (picks) => saved(await savePicks(biome.key, picks))}
        completeLabel="Save"
      />
      {question}
    </>
  );
}

function Edit({ biome, picks }: { biome: Profile; picks: BiomePicks }) {
  const [unsaved, setUnsaved] = useState(false);
  const { question } = useLeaveQuestion({ unsaved, why: `Your change to ${biome.name} isn’t saved yet.`, lostOnReload: true });
  const save = useCallback(async (now: BiomePicks) => void (await savePicks(biome.key, now)), [biome.key]);
  return (
    <>
      <QuestionsPage mode="edit" name={biome.name} initial={picks} rail={plan} onSave={save} onUnsaved={setUnsaved} />
      {question}
    </>
  );
}
