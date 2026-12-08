import js from '@eslint/js'
import {defineConfig} from 'eslint/config'
import hooks from 'eslint-plugin-react-hooks'
import globals from 'globals'
import tseslint from 'typescript-eslint'

export default defineConfig(
  {
    files: ['**/*.{js,ts,tsx}'],
    extends: [js.configs.recommended],
    linterOptions: {noInlineConfig: true},
    rules: {
      'max-lines': ['warn', 300],
      'max-lines-per-function': ['warn', 50],
    },
  },
  {
    files: ['**/*.{ts,tsx}'],
    extends: [tseslint.configs.recommended],
  },
  {
    files: ['src/**/*.{ts,tsx}'],
    languageOptions: {globals: globals.browser},
    plugins: {'react-hooks': hooks},
    rules: {
      'react-hooks/rules-of-hooks': 'error',
      'react-hooks/exhaustive-deps': 'error',
    },
  },
)
