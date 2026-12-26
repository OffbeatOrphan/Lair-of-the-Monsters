// The addresses of the questions page. No link leads here yet and nothing is saved: the answers live in the browser's
// history entry, so a reload keeps them, until the settings API is wired in.
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router';
import { notSetUp, type BiomeDraft, type BiomePicks } from '@/biome';
import { QuestionsPage } from '@/biome/QuestionsPage';

const FIRST = 'King of the Kaiju';

interface Kept {
  name?: string;
  draft?: BiomeDraft;
  picks?: BiomePicks;
}

function useKept() {
  const navigate = useNavigate();
  const { pathname, search, state } = useLocation();
  return { kept: (state ?? {}) as Kept, keep: (next: Kept) => void navigate(pathname + search, { replace: true, state: next }), navigate };
}

/** /setup/biome: the first Biome, in the first set-up. */
export function SetUpBiomeStep() {
  const { kept, keep, navigate } = useKept();
  return (
    <QuestionsPage
      mode="setup"
      name={FIRST}
      initial={kept.draft ?? notSetUp()}
      onDraft={(draft) => keep({ draft })}
      onComplete={(picks) => void navigate('/biomes/default', { state: { name: FIRST, picks } })}
    />
  );
}

/** /biomes/new?name=…: another Biome. */
export function AddBiomePage() {
  const { kept, keep, navigate } = useKept();
  const name = useSearchParams()[0].get('name') || 'your Biome';
  return (
    <QuestionsPage
      mode="add"
      name={name}
      initial={kept.draft ?? notSetUp()}
      onDraft={(draft) => keep({ draft })}
      onComplete={(picks) => void navigate('/biomes/added', { state: { name, picks } })}
      onCancel={() => void navigate('/results')}
    />
  );
}

/** /biomes/:id: a Biome's answers, each to change by itself; one that has none yet is asked from the start. */
export function BiomePage() {
  const { kept, keep } = useKept();
  const { id } = useParams();
  const name = kept.name ?? (id === 'default' ? FIRST : 'your Biome');
  if (!kept.picks) {
    return (
      <QuestionsPage
        key={`${id} asked`}
        mode="add"
        name={name}
        initial={kept.draft ?? notSetUp()}
        onDraft={(draft) => keep({ name, draft })}
        onComplete={(picks) => keep({ name, picks })}
        completeLabel="Save"
      />
    );
  }
  return <QuestionsPage key={id} mode="edit" name={name} initial={kept.picks} onSave={(picks) => keep({ name, picks })} />;
}
