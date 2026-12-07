import { test, expect, type Page } from '@playwright/test';
import { mkdir } from 'node:fs/promises';

async function capture(page: Page, name: string) {
  if (process.env.CAPTURE_PORTFOLIO_SHOTS !== '1') return;
  await mkdir('../docs/screenshots', { recursive: true });
  await page.waitForFunction(() => Array.from(document.querySelectorAll('#root [style*="opacity"]'))
    .every(element => { const opacity = Number(getComputedStyle(element).opacity); return opacity === 0 || opacity === 1; }));
  await page.evaluate(() => {
    const banner = document.createElement('div');
    banner.id = 'mock-evidence-banner';
    banner.textContent = 'MOCK MODE — Dữ liệu giả lập, không phải kết quả AWS';
    banner.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:9999;padding:6px;background:#fef3c7;color:#78350f;text-align:center;font:12px system-ui';
    document.body.appendChild(banner);
    document.body.dataset.previousPadding = document.body.style.paddingTop;
    document.body.style.paddingTop = '28px';
  });
  await page.screenshot({ path: `../docs/screenshots/${name}.png`, fullPage: false, animations: 'disabled' });
  await page.locator('#mock-evidence-banner').evaluate(element => element.remove());
  await page.evaluate(() => { document.body.style.paddingTop = document.body.dataset.previousPadding || ''; delete document.body.dataset.previousPadding; });
}

test('mock enrollment, scan, manual review, confirmation and memory-only session', async ({ page }) => {
  test.setTimeout(60000);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.route('https://**/*', route => route.abort()); // No AWS or other external services.
  await page.goto('/');
  await capture(page, '01-login-mock');
  await page.getByPlaceholder('giangvien@university.edu.vn').fill('portfolio@example.com');
  await page.getByPlaceholder('••••••••').fill('MockOnly123');
  await page.getByRole('button', { name: 'Đăng Nhập Vào Hệ Thống' }).click();
  await page.getByRole('button', { name: 'Lớp học', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Lớp Học Của Tôi' })).toBeVisible();
  await expect(page.getByText('Đang tải danh sách lớp học...')).toHaveCount(0);
  await expect(page.getByText('Điện toán đám mây - IT001').first()).toBeVisible();
  await capture(page, '02-classes-mock');
  await page.getByText('Điện toán đám mây - IT001').first().click();
  await page.getByRole('button', { name: 'Chụp mặt', exact: true }).first().click();
  await expect(page.getByRole('button', { name: /Hoàn Tất Đăng Ký/ })).toBeDisabled();
  await page.getByRole('checkbox').check();
  const jpeg = await page.evaluate(() => {
    const canvas = document.createElement('canvas');
    canvas.width = 600; canvas.height = 600;
    const context = canvas.getContext('2d')!;
    context.fillStyle = '#2563eb'; context.fillRect(0, 0, 600, 600);
    context.fillStyle = '#fff'; context.font = '36px sans-serif'; context.fillText('SYNTHETIC MOCK', 90, 300);
    return canvas.toDataURL('image/jpeg').split(',')[1];
  });
  const file = { name: 'synthetic.jpg', mimeType: 'image/jpeg', buffer: Buffer.from(jpeg, 'base64') };
  await page.locator('input[type=file]').setInputFiles(file);
  await expect(page.getByText('1/3 ảnh', { exact: true })).toBeVisible();
  await page.locator('input[type=file]').setInputFiles(file);
  await expect(page.getByText('2/3 ảnh', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Đóng giao diện camera' }).click();
  await capture(page, '03-enrollment-mock');
  await page.getByRole('button', { name: /Hoàn Tất Đăng Ký/ }).click();
  await expect(page.getByRole('heading', { name: 'Đăng Ký Khuôn Mặt Sinh Viên' })).toHaveCount(0, { timeout: 10000 });
  await page.getByRole('button', { name: 'Bắt Đầu Quét', exact: true }).click();
  await page.locator('input[type=file]').setInputFiles(file);
  await expect(page.getByText('CÁC GÓC ẢNH ĐÃ CHỤP (1)', { exact: true })).toBeAttached();
  await page.getByRole('button', { name: 'Đóng giao diện camera' }).click();
  await page.getByRole('button', { name: /Tiến Hành Quét AI/ }).click();
  await expect(page.getByRole('heading', { name: 'Đối Soát Kết Quả Nhận Diện AI' })).toBeVisible();
  await capture(page, '04-review-mock');
  const resolve = page.getByTitle('Chuyển sang Có mặt');
  while (await resolve.count()) await resolve.first().click();
  await page.getByRole('button', { name: /Xác Nhận & Gửi Thông Báo/ }).click();
  await page.getByRole('button', { name: 'Đồng Ý & Gửi Email Cảnh Báo' }).click();
  await expect(page.getByRole('heading', { name: 'Đối Soát Kết Quả Nhận Diện AI' })).toHaveCount(0, { timeout: 10000 });
  await expect(page.getByText('Đã chốt', { exact: true }).first()).toBeVisible();
  await capture(page, '05-history-mock');
  const storage = await page.evaluate(() => JSON.stringify({ local: { ...localStorage }, session: { ...sessionStorage } }));
  expect(storage).not.toContain('mock-jwt');
  await page.reload();
  await expect(page.getByPlaceholder('giangvien@university.edu.vn')).toBeVisible();
});

test('service worker never caches API or biometric image fetches', async ({ page, context }) => {
  await page.goto('/');
  await page.evaluate(async () => { await navigator.serviceWorker.ready; });
  await page.waitForFunction(() => !!navigator.serviceWorker.controller);
  const probe = Date.now();
  const paths = [`/api/cache-probe?test=${probe}`, `/biometric-probe.jpeg?test=${probe}`];
  await page.evaluate(async urls => { for (const url of urls) await fetch(url); }, paths);
  const cached = await page.evaluate(async () => {
    const keys = await caches.keys();
    return (await Promise.all(keys.map(async key => (await (await caches.open(key)).keys()).map(request => request.url)))).flat();
  });
  expect(cached.some(url => url.includes('cache-probe') || url.includes('biometric-probe'))).toBe(false);
  await context.setOffline(true);
  const result = await page.evaluate(async urls => Promise.all(urls.map(async url => {
    try { await fetch(url); return 'served'; } catch { return 'network-failed'; }
  })), paths);
  expect(result).toEqual(['network-failed', 'network-failed']);
});
