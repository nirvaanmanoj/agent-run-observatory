# Security review

Reviewed on 2026-12-29 by reading all server, SDK and forwarder code, measuring suspected problems and testing
the fixes. This was a review by the project's own author and tools, not an independent audit.

## Found and fixed

| Problem | Effect | Fix |
|---|---|---|
| The pattern that finds JSON web tokens took time that grew with the square of the text size | One logged-in user could block the server with a single 1 MB request, and hostile tool output could stall an agent through the SDK | The pattern reads each word once. 1 MB takes 1 to 2 seconds |
| Criteria and evaluations did not count as stored data | One account could fill the shared database | They count towards the 50 MB per user, with lower limits for each |
| Database errors in the log contained the values of the query | Emails and trace data in the host's logs | Values are left out |
| The server did not redact agent names, and some token formats were missed | Secrets could be stored | Agent names are redacted. GitLab, npm, Hugging Face and basic login formats added |
| The database connection was encrypted without proving who answers | Someone inside the network path could pose as the database | Channel binding is required on encrypted connections |
| API responses did not forbid browsers to guess the content type | Low: a second layer of protection was missing | `X-Content-Type-Options: nosniff` |

## Checked, with tests

- Every project route hides other people's projects. Keys reach only their own project, and only `manage` keys read.
- Passwords use Argon2id. Keys and login tokens are stored only as hashes. Login tokens work once.
- The login cookie cannot be read by scripts, and nothing is kept in browser storage.
- Other sites cannot use the login routes. Unknown emails and wrong passwords get the same answer.
- Hostile text in a trace is shown as text. The browser tests run with the real content security policy.
- Request size, text size, nesting, number of runs, and requests per minute are limited.
- Errors show no internal details, and rejected input is not repeated back.
- No query is built from text, and no code sent by a user is executed.
- No known vulnerabilities in the installed Python packages (OSV database) or npm packages (`npm audit`) on that date.

## Accepted risks

| Risk | Why it is accepted for now |
|---|---|
| Email addresses are not verified, and registering shows whether an address has an account | Needs an email service. Attempts are limited to 10 an hour per address |
| No password reset, password change or account deletion | Planned before inviting many users |
| Request limits are in memory: they reset on restart and suit one server process | The free plan runs one process |
| Someone with many accounts or keys can slow the small server, or fill the database until it refuses new data | Reading keeps working. `REGISTRATION_OPEN=false` stops new accounts |
| Requests that skip the site and go straight to the backend share one limit | They cannot use up the limits of visitors to the site |
| Redaction recognises known patterns and cannot catch every secret | Documented. `capture_content=False` sends no content |
| Python dependencies have version ranges, so a new build can contain newer releases | CI tests every push, but not with the exact versions that Render installs |
