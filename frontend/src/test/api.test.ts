import { afterEach, describe, expect, it, vi } from 'vitest';

afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); });

describe('production rate limiting', () => {
  it('translates a real HTTP 429 and does not silently retry POSTs', async () => {
    vi.resetModules();
    vi.stubEnv('VITE_USE_MOCK', 'false');
    const fetch = vi.fn().mockResolvedValue(new Response('{}', { status: 429 }));
    vi.stubGlobal('fetch', fetch);
    const { apiService } = await import('../services/api');
    await expect(apiService.createClass('synthetic-token', 'Mock class')).rejects.toThrow(/429.*chờ/);
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});
