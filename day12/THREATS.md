# Security Threat Analysis – Ticket Management API

## 1. Broken Access Control (OWASP A01)

**Threat:** An employee may try to access another employee's tickets or perform actions reserved for agents.

**Possible Impact:**
- Unauthorized access to private ticket information.
- Unauthorized modification or deletion of tickets.
- Exposure of other users' comments.

**Mitigation Implemented:**
- JWT authentication is required for protected endpoints.
- Employees can access only their own tickets.
- Agents have permission to access all tickets.
- Agent-only operations use role-based authorization.
- Ticket ownership is checked before allowing access.

**Verification:** Authorization tests confirm that unauthorized requests are rejected.

## 2. Cryptographic Failures (OWASP A04)

**Threat:** Passwords or authentication secrets may be exposed if stored or managed insecurely.

**Possible Impact:**
- User account compromise.
- Unauthorized access to the application.
- Exposure of sensitive user credentials.

**Mitigation Implemented:**
- Passwords are hashed using Argon2.
- Plain-text passwords are never stored in the database.
- JWT uses the HS256 signing algorithm.
- JWT secret must be provided through an environment variable and contain at least 32 characters.
- Access tokens expire after 15 minutes.

**Verification:** Password hashing and JWT authentication are tested.

## 3. Authentication Failures (OWASP A07)

**Threat:** Attackers may repeatedly attempt to guess user passwords or misuse authentication tokens.

**Possible Impact:**
- Brute-force password attacks.
- Unauthorized account access.
- Continued access by inactive users.

**Mitigation Implemented:**
- Login verifies passwords using Argon2.
- Unknown users and incorrect passwords receive the same generic error.
- Login attempts are limited to five failures per username within 15 minutes.
- The sixth failed attempt returns HTTP 429.
- Inactive users cannot log in or access protected endpoints.
- JWT tokens are validated before granting access.

**Limitation:** The rate limiter uses in-memory storage and is suitable for a single-server setup. A multi-server deployment should use shared storage such as Redis.

## 4. Security Misconfiguration (OWASP A07 / A02)

**Threat:** Incorrect application settings may expose the API or authentication secrets.

**Possible Impact:**
- Unauthorized cross-origin requests.
- Exposure of authentication secrets.
- Increased attack surface due to insecure configuration.

**Mitigation Implemented:**
- CORS allows only the configured frontend origin: `http://localhost:5173`.
- JWT secret is not hardcoded as a fallback.
- The application refuses to start if the JWT secret is missing or shorter than 32 characters.
- Environment files are excluded through `.gitignore`.

**Limitation:** Production deployment requires updating the allowed CORS origin and using HTTPS.

## 5. Authorization and Business Logic Abuse (OWASP A01 / A06)

**Threat:** Users may manipulate request data to assign roles, modify ticket ownership or submit invalid information.

**Possible Impact:**
- Privilege escalation.
- Unauthorized ticket assignment.
- Invalid or unexpected application data.

**Mitigation Implemented:**
- Public user registration creates employees only.
- The registration schema does not accept a user-supplied role.
- Ticket ownership is determined from the authenticated user.
- Pydantic schemas validate incoming request data.
- Ticket descriptions have minimum and maximum length restrictions.
- SQLAlchemy ORM is used for database operations.

**Verification:** Registration, authorization and input-validation tests are included in the test suite.

## 6. Vulnerable and Outdated Components (OWASP A03)

**Threat:** Third-party Python or JavaScript packages may contain known security vulnerabilities.

**Possible Impact:**
- Exploitation of vulnerable dependencies.
- Unauthorized access or application compromise.
- Unexpected application behavior.

**Mitigation Implemented:**
- Python dependencies are checked using `pip-audit`.
- Frontend dependencies are checked using `npm audit`.
- Bandit is used for Python static security analysis.
- Semgrep OSS is used for additional static code analysis.
- Dependency versions are managed using project lock files.

**Verification Results:**
- Python dependency audit: No known vulnerabilities found.
- Frontend dependency audit: 0 vulnerabilities.
- Bandit: 0 medium- or high-severity findings.
- Semgrep OSS: 0 findings.

---

## Overall Security Testing Summary

| Security Check | Result |
|---|---|
| Automated project tests | 52 passed |
| Bandit | 0 medium/high findings |
| Semgrep OSS | 0 findings |
| Python pip-audit | No known vulnerabilities |
| Frontend npm audit | 0 vulnerabilities |
| Login rate limiting | Verified |
| Inactive-user protection | Verified |
| JWT authentication | Verified |
| Role-based authorization | Verified |

## Conclusion

The Ticket Management API includes authentication, role-based authorization, password hashing, JWT validation, login rate limiting and input validation.

Static security analysis and dependency audits were performed to identify common security issues. All 52 automated project tests passed.

These checks improve application security, but they do not guarantee that the application is completely free from vulnerabilities.