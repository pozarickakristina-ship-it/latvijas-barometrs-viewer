# Latvijas barometrs — klientu pārskati

Standalone viewer for frozen, explicitly shared survey reports. A report requires
both an unguessable link and a separate access code. No Google login is needed.
The root page lists no reports. The viewer cannot edit projects or upload data.

## Deployment

Copy ONLY this directory into a separate public repository. Do not make the
research-hub repository public or copy its history, datasets, HTML reports or secrets.
In Streamlit Community Cloud choose the new repository, branch main, entrypoint
app.py, Python 3.12. A public repository avoids the one-private-app limitation.
Keep the existing editor private.

Configure the viewer's Streamlit secrets (never commit the actual connection URL):

```toml
[reports]
database_url = "<server-side PostgreSQL connection URL>"
```

Use a database account restricted to SELECT on research_hub.rh_report_shares,
SELECT and UPDATE on research_hub.rh_report_codes. Enable matching RLS policies
for that role. It needs no access to respondent records, project tables or editor
accounts. The schema and code verifiers are created by the private editor.

In the editor's existing [collaboration] secrets add reports_url with the new
viewer's HTTPS origin. Newly generated links will use it. Old links pointing to
the private editor must be reissued or have their origin changed. Old copies
without a code remain inaccessible until the author generates a code in the
editor. Do not include the access code in the URL or in the same message as it.

## Behaviour

- Existing frozen report and demographic group formats remain supported.
- Every request and export rechecks code, expiry and revocation, including cache hits.
- Five failed attempts per report per minute are persisted in PostgreSQL.
- The server-side unlocked session lasts at most eight hours. Closing it clears
  its grant and report cache. Downloads already saved by a client cannot be revoked.
- Link and code holders may forward them. This is bearer access, not named-user access.
- The generic public landing page may be discoverable. Report contents are code gated;
  URL obscurity and noindex tags are not access controls.
- XLSX contains native editable charts, one chart per sheet and all source data on
  the visible dati worksheet. The viewer reads the frozen copy, never live data.

## Checks

Install pytest and openpyxl in the test environment, then run `PYTHONPATH=. pytest -q tests` from this directory. Tests use only synthetic
fixtures. Open exported XLSX in Microsoft Excel before calling its compatibility
verified; structural checks and opening with other libraries are not equivalent.
