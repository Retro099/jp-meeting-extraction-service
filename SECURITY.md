# Security

## Reporting a problem

Please open a GitHub issue **without** secrets, keys or personal data, or contact the maintainer through the
[GitHub profile](https://github.com/Retro099). Do not test the live endpoint with real customer notes.

## What is in place

- `POST /extract` needs an API key (constant-time check). `GET /health` is public and makes no model call.
- Prompt-injection defences are on in production. Measured result: 8.3% attack success on 20 held-out attacks
  (30% with defences off). Two known attacks still get through (H004, H019); see the README and
  [docs/failure-modes.md](docs/failure-modes.md).
- Logs hold no note text, no extracted values, no headers and no keys ([docs/observability.md](docs/observability.md)).
- GitHub deploys to AWS through OIDC. No AWS keys are stored in GitHub ([docs/oidc-setup.md](docs/oidc-setup.md)).
- All test data is synthetic.

Full analysis (STRIDE, what is mitigated and what is not): [docs/threat-model.md](docs/threat-model.md).
