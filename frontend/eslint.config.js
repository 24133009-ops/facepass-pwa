import js from '@eslint/js';
import tseslint from 'typescript-eslint';

export default tseslint.config(
  { ignores: ['dist/**', '.portfolio-build/**', 'node_modules/**', 'playwright-report/**', 'test-results/**'] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ['**/*.{ts,tsx,js}'],
    languageOptions: { globals: { window: 'readonly', document: 'readonly', console: 'readonly',
      requestAnimationFrame: 'readonly', cancelAnimationFrame: 'readonly', performance: 'readonly',
      Blob: 'readonly', URL: 'readonly', FileReader: 'readonly', Image: 'readonly', navigator: 'readonly',
      setTimeout: 'readonly', clearTimeout: 'readonly', setInterval: 'readonly', clearInterval: 'readonly',
      HTMLVideoElement: 'readonly', HTMLInputElement: 'readonly', HTMLImageElement: 'readonly',
      MediaStream: 'readonly', MediaTrackConstraints: 'readonly', FormData: 'readonly', fetch: 'readonly',
      crypto: 'readonly', URLSearchParams: 'readonly', process: 'readonly', __dirname: 'readonly' } },
    rules: { 'no-undef': 'off' } // TypeScript's noEmit check owns unresolved browser/type names.
  }
);
