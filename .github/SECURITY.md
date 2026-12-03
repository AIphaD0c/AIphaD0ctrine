# Security policy

AIphaD0ctrine is a public repository. Treat code, commits, issues, PRs,
Actions logs and artifacts as public. Never commit credentials, private
production media, account data or confidential inputs.

Report suspected vulnerabilities privately through GitHub private
vulnerability reporting if enabled, or contact the repository owner
privately. Do not post secrets or exploit details in public issues.
Revoke exposed credentials promptly; deleting a commit is not revocation.

Automation may propose or prepare bounded work. It may not broaden its
authority, bypass review, write to main, merge its own changes or modify
secret settings. See docs/D1_SECURITY.md for server prerequisites and
limitations. Disable affected workflows and revoke their credentials
if compromise is suspected.
