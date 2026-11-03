# 정부 보고서 서식 스킬 (한글 HWPX)

KDI 경제교육·정보센터 [정책자료](https://eiec.kdi.re.kr/policy/materialList.do?topic=P)에 게시된 부처별 보고서·보도자료를 분석해
**공통 서식 규칙**을 정리하고, 그 규칙대로 한글(HWPX) 문서를 자동 조판하는 Claude 스킬입니다.

- 스킬 위치: `.claude/skills/korean-gov-report/` — 이 저장소에서 Claude Code를 쓰면 자동으로 인식됩니다.
- claude.ai(웹·앱)에서 모든 대화에 쓰려면: `skill-package/korean-gov-report.zip`을 **설정 → 기능(Capabilities) → 스킬 → 스킬 업로드**로 올리세요.
- 규칙: `references/style-guide.md`(기호·문체·표기·조판 수치), `document-types.md`(유형별 골격), `institution-notes.md`(기관별 차이)
- 실행:
  ```bash
  python3 .claude/skills/korean-gov-report/scripts/lint_report.py 문서.txt
  python3 .claude/skills/korean-gov-report/scripts/gov_report.py 문서.txt -o 문서.hwpx
  ```

---

# React + TypeScript + Vite

This template provides a minimal setup to get React working in Vite with HMR and some Oxlint rules.

Currently, two official plugins are available:

- [@vitejs/plugin-react](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react) uses [Oxc](https://oxc.rs)
- [@vitejs/plugin-react-swc](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react-swc) uses [SWC](https://swc.rs/)

## React Compiler

The React Compiler is not enabled on this template because of its impact on dev & build performances. To add it, see [this documentation](https://react.dev/learn/react-compiler/installation).

## Expanding the Oxlint configuration

If you are developing a production application, we recommend enabling type-aware lint rules by installing `oxlint-tsgolint` and editing `.oxlintrc.json`:

```json
{
  "$schema": "./node_modules/oxlint/configuration_schema.json",
  "plugins": ["react", "typescript", "oxc"],
  "options": {
    "typeAware": true
  },
  "rules": {
    "react/rules-of-hooks": "error",
    "react/only-export-components": ["warn", { "allowConstantExport": true }]
  }
}
```

See the [Oxlint rules documentation](https://oxc.rs/docs/guide/usage/linter/rules) for the full list of rules and categories.
