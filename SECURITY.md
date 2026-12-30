# Security

Supported version: 2.x. **Versions 1.0.0 to 1.1.2 are vulnerable. Do not use them on a network you do not fully control.**

| Problem in 1.x | Effect |
|---|---|
| The `user_id` sent in clear in HELLO was also the key of the authentication HMAC | Anyone who saw one connection could then impersonate that agent |
| The client never checked the server's key | Any machine could pose as any agent |
| Unsigned messages were accepted, and there was no replay protection | Weaker message integrity than documented |

Please report vulnerabilities privately, through "Report a vulnerability" in the repository's Security tab or at contact@fbfconsulting.org, rather than in a public issue.
