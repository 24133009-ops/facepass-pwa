import { afterEach, describe, expect, it, vi } from 'vitest';

afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); vi.useRealTimers(); });

async function service(transport = 'batch') {
  vi.resetModules();
  vi.stubEnv('VITE_USE_MOCK', 'false');
  vi.stubEnv('VITE_ATTENDANCE_TRANSPORT', transport);
  return (await import('../services/api')).apiService;
}

describe('AWS scan transport', () => {
  it('uses the server-scoped session ID from 202 to retrieve the complete batch', async () => {
    const api = await service();
    const result = { sessionId: 'scoped', photoCount: 3, present: [], absent: [], uncertain: [] };
    const fetch = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({ sessionId: 'scoped' }), { status: 202 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(result)));
    vi.stubGlobal('fetch', fetch);
    await expect(api.scanAttendance('synthetic', 'class', 'upload', ['0.jpg', '1.jpg', '2.jpg'])).resolves.toEqual(result);
    expect(fetch.mock.calls[0][1].method).toBe('POST');
    expect(fetch.mock.calls[1][0]).toContain('/attendance/scoped/result');
    expect(fetch.mock.calls[1][1].cache).toBe('no-store');
  });

  it('propagates failed async scans instead of fabricating absent students', async () => {
    const api = await service();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ error: 'Scan failed' }), { status: 422 })));
    await expect(api.waitForAttendanceResult('synthetic', 'class', 'session')).rejects.toThrow('Scan failed');
  });

  it('polls pending results without resubmitting the photo batch', async () => {
    vi.useFakeTimers();
    const api = await service();
    const fetch = vi.fn().mockResolvedValueOnce(new Response('{}', { status: 202 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ sessionId: 'done' })));
    vi.stubGlobal('fetch', fetch);
    const pending = api.waitForAttendanceResult('synthetic', 'class', 'session');
    await vi.runAllTimersAsync();
    await expect(pending).resolves.toEqual({ sessionId: 'done' });
    expect(fetch).toHaveBeenCalledTimes(2);
    expect(fetch.mock.calls.every(call => call[1].method === undefined)).toBe(true);
  });

  it('keeps the shared single-photo stack compatible without calling its missing scan POST', async () => {
    const api = await service('legacy-s3');
    expect(api.attendancePhotoLimit()).toBe(1);
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({ sessionId: 'shared' })));
    vi.stubGlobal('fetch', fetch);
    await expect(api.scanAttendance('synthetic', 'class', 'shared', ['photo.jpg'])).resolves.toEqual({ sessionId: 'shared' });
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(fetch.mock.calls[0][0]).toContain('/shared/result');
    await expect(api.scanAttendance('synthetic', 'class', 'shared', ['one.jpg', 'two.jpg'])).rejects.toThrow(/một ảnh/);
  });
});
