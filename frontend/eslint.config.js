import js from "@eslint/js";
import reactHooks from "eslint-plugin-react-hooks";
import tseslint from "typescript-eslint";

export default tseslint.config(
  { ignores: ["dist", "test-results"] },
  js.configs.recommended,
  tseslint.configs.strict,
  {
    files: ["**/*.mjs"], // these run in Node.js
    languageOptions: {
      globals: { process: false, Buffer: false, Headers: false, URL: false },
    },
  },
  {
    files: ["src/**"],
    plugins: { "react-hooks": reactHooks },
    rules: {
      "react-hooks/rules-of-hooks": "error",
      "react-hooks/exhaustive-deps": "error",
    },
  },
);
