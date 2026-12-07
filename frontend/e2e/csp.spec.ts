import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';

test('built PWA renders with template CSP and blocks inline scripts', async ({ page }) => {
  const template = readFileSync('../backend/template.yaml', 'utf8');
  const policy = template.match(/ContentSecurityPolicy: !Sub "([^"]+)"/)?.[1];
  expect(policy).toBeTruthy();
  const csp = policy!.replaceAll('${AWS::Region}', 'ap-southeast-1')
    .replaceAll('${AWS::AccountId}', '000000000000').replaceAll('${Stage}', 'test')
    .replaceAll('${ApiConnectOrigin}', 'https://example.execute-api.ap-southeast-1.amazonaws.com');
  await page.route('**/*', async route => {
    if (!route.request().url().startsWith('http://127.0.0.1:4173/')) return route.abort();
    const response = await route.fetch();
    await route.fulfill({ response, headers: { ...response.headers(), 'content-security-policy': csp } });
  });
  await page.goto('/');
  await expect(page.getByPlaceholder('giangvien@university.edu.vn')).toBeVisible();
  await expect(page.locator('#app-splash')).toHaveCount(0);
  await page.evaluate(() => {
    const script = document.createElement('script');
    script.textContent = "document.documentElement.dataset.inlineExecuted = 'yes'";
    document.head.appendChild(script);
  });
  expect(await page.locator('html').getAttribute('data-inline-executed')).toBeNull();
});
