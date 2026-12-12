# Responsible-office directory

Who is responsible for a complaint is decided in layers, each owned differently:

| Data | Where it lives | How it changes |
|---|---|---|
| Offices: corporation → zone → ward, and the wards each covers | database, **generated** | `make directory` (and every bootstrap) rebuilds it from the loaded GBA ward layer |
| Standard posts per office kind | `position_templates.csv` (this folder) | reviewed pull request |
| Agencies (GBA, 5 corporations, BWSSB) | `agencies.csv` | reviewed pull request |
| Category → department routing | database; `routing.csv` holds the **defaults** for rules not set yet | **Admin page → Complaint routing** upload |
| Officer contacts (name, email, phone, verification) | database | **Admin page → Officer contacts** upload (or `python -m app.cli directory import contacts FILE --apply`) |

## Updating contacts (admins)
1. Sign in as an admin, open **Profile → Admin**. (Grant the role with
   `docker compose run --rm user-migrate python -m app.cli grant-admin PHONE`; the demo admin is 9000000001.)
2. **Current data (.csv)** downloads every post with its office, title and current contact.
3. Edit it in a spreadsheet. The page lists every column, whether it is required, allowed values and an example.
4. Save as **CSV UTF-8**, upload, press **Check file**: nothing is saved; you see every problem by spreadsheet
   line, or a preview of each field that would change.
5. **Apply**. The upload is recorded with who did it and the file itself (downloadable from Upload history,
   which is also how to roll back: re-upload an earlier file).

Rules (any failing row rejects the whole file):
* `status=verified` needs `source_url`, `verified_at` (not in the future), `verified_by`, and an email or phone.
* Mail is only ever **sent** to `verified` contacts with an email. Others show as "contact not verified".
* `demo` contacts must use a `.invalid` address or the configured `DIRECTORY_DEMO_EMAIL`.
* Mail goes to the **post** (position code), not the person: a transfer changes one row, not the routing.
* Mode *update* changes only the rows in the file; *replace* also clears posts missing from it.

## Placeholders (demo mode)
With `SEED_DEMO_DATA=true` in development, every post nobody has filled in gets a stable fictional name and the
email in `DIRECTORY_DEMO_EMAIL` (set in `.env`, never committed; `<post>@demo.aasha.invalid` when empty).
Uploaded contacts are never overwritten by placeholders. Post titles follow BBMP practice: confirm them with
each corporation before going live.
