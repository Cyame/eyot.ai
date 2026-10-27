import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from '@/lib/api';
import type { EntityDetail } from '@/lib/api/entities';
import { resolveError } from '@/lib/apiError';

export default function GeneReleaseForm({
  entity,
  onPublished,
}: {
  entity: EntityDetail;
  onPublished: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const [id, setId] = useState('');
  const [version, setVersion] = useState('');
  const [manifest, setManifest] = useState('');
  const [migrations, setMigrations] = useState('[]');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState('');
  async function selectGene(geneId: string) {
    setId(geneId);
    setManifest('');
    setVersion('');
    setMigrations('[]');
    setResult('');
    setError(null);
    if (!geneId) return;
    setBusy(true);
    try {
      const gene = await api<{ manifest: Record<string, unknown> | null; scope: string }>(
        `/ai-genes/${geneId}`,
      );
      if (gene.scope === 'system') {
        setId('');
        throw new Error(t('configuration.systemReadonly'));
      }
      setManifest(JSON.stringify(gene.manifest ?? { capabilities: [] }, null, 2));
    } catch (e) {
      setError(resolveError(t, e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <details className="rounded border border-line p-3 text-sm">
      <summary>{t('configuration.publishTitle')}</summary>
      <p className="my-2 text-xs text-muted">{t('configuration.publishHint')}</p>
      <select
        disabled={busy}
        value={id}
        onChange={(e) => void selectGene(e.target.value)}
        aria-label={t('configuration.publishGene')}
        className="rounded border border-line bg-surface p-1"
      >
        <option value="">{t('configuration.publishGene')}</option>
        {entity.ai_genes
          .filter((g) => g.id)
          .map((g) => (
            <option key={g.id} value={g.id}>
              {g.slug}
            </option>
          ))}
      </select>
      {id && (
        <div className="mt-2 space-y-2">
          <label className="block">
            {t('configuration.versionLabel')}
            <input
              className="ml-2 rounded border border-line p-1"
              value={version}
              onChange={(e) => setVersion(e.target.value)}
              placeholder="v0.1.1"
            />
          </label>
          <label className="block">
            {t('configuration.manifestLabel')}
            <textarea
              className="block w-full rounded border border-line bg-surface p-2 font-mono text-xs"
              rows={8}
              value={manifest}
              onChange={(e) => setManifest(e.target.value)}
            />
          </label>
          <label className="block">
            {t('configuration.migrationsLabel')}
            <textarea
              className="block w-full rounded border border-line bg-surface p-2 font-mono text-xs"
              rows={5}
              value={migrations}
              onChange={(e) => setMigrations(e.target.value)}
            />
          </label>
          <p className="text-xs text-muted">{t('configuration.migrationHint')}</p>
          <button
            type="button"
            disabled={busy || !manifest}
            className="rounded border border-line px-3 py-1 disabled:opacity-50"
            onClick={() => {
              setBusy(true);
              setError(null);
              void (async () => {
                try {
                  const row = await api<{ display_version: string }>(`/ai-genes/${id}/versions`, {
                    method: 'POST',
                    body: JSON.stringify({
                      version: version || null,
                      manifest: JSON.parse(manifest),
                      migrations: JSON.parse(migrations),
                    }),
                  });
                  setResult(row.display_version);
                  await onPublished();
                } catch (e) {
                  setError(resolveError(t, e));
                } finally {
                  setBusy(false);
                }
              })();
            }}
          >
            {t('configuration.publish')}
          </button>
        </div>
      )}
      {result && <p role="status">{t('configuration.published', { version: result })}</p>}
      {error && (
        <p role="alert" className="text-danger">
          {error}
        </p>
      )}
    </details>
  );
}
