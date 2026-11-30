import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";
import jsxA11y from "eslint-plugin-jsx-a11y";
import prettier from "eslint-config-prettier/flat";

export default defineConfig([
  ...nextVitals,
  ...nextTs,
  // eslint-config-next already registers the jsx-a11y plugin; add its strict rule set on top.
  { files: ["**/*.{js,jsx,ts,tsx}"], rules: jsxA11y.flatConfigs.strict.rules },
  {
    // Scrollable regions must be keyboard-focusable (axe: scrollable-region-focusable).
    // Allow tabIndex on labelled role="region" wrappers only.
    files: ["**/*.{js,jsx,ts,tsx}"],
    rules: {
      "jsx-a11y/no-noninteractive-tabindex": [
        "error",
        { tags: [], roles: ["tabpanel", "region"], allowExpressionValues: true },
      ],
    },
  },
  prettier,
  globalIgnores([
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
    "coverage/**",
    "playwright-report/**",
    "test-results/**",
  ]),
]);
