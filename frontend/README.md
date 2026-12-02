# Frontend: AI Weather Risk Analyst

React 19 + TypeScript + Vite + Tailwind CSS 4, scaffolded with create-vite (react-ts template).

```bash
npm ci            # install exact locked dependencies
npm run dev       # http://localhost:5173 ; /api is proxied to FastAPI on 127.0.0.1:8000
npm run typecheck
npm run build
```

The UI calls only the relative `/api`. The design is in [docs/architecture.md](../docs/architecture.md) §9.
