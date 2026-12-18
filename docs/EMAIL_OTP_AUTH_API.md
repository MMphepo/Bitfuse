# Email OTP authentication API

All paths below are relative to `/api/v1/auth/`. Email addresses are matched
case-insensitively. OTPs are six-digit numeric codes, expire after five
minutes, and allow at most five verification attempts. A successful first
login creates the normal session and JWT pair; no JWT is returned before then.

## First-login verification

| Method and path | Authentication | Request | Success |
|---|---|---|---|
| `POST /register/` | Public; reCAPTCHA when enabled | Existing registration fields: `first_name`, `last_name`, `email`, `phone_number`, `password`, `password_confirmation`, and `recaptcha_token` | `201` with `data.email` and `data.verification_required: true`; no session or tokens |
| `POST /login/` | Public; reCAPTCHA when enabled | `email` or `username`, `password`, and `recaptcha_token` | Verified accounts receive the existing user and token response. Unverified accounts receive `200` with `data.email` and `data.verification_required: true`; no session or tokens |
| `POST /google/` | Public; optional reCAPTCHA when enabled | `credential` (or `id_token`) and optional `recaptcha_token` | Verified accounts receive the existing user and token response. Unverified accounts receive `200` with `data.email` and `data.verification_required: true`; no session or tokens |
| `POST /email-otp/request/` | Public; reCAPTCHA when enabled (`email_otp` action) | `email`, optional `recaptcha_token` | `200` with a generic message, whether or not an eligible account exists |
| `POST /email-otp/verify/` | Public | `email`, `code` (or `otp`) | `200` with `data.user` and `data.tokens.access` / `data.tokens.refresh`; marks first-login verification complete and creates a session |

Registration and the first successful password or Google login send a code
automatically. `/email-otp/request/` is for resending it. Resends have a
60-second cooldown and limits of five per hour and ten per day per user.

## Password reset

| Method and path | Authentication | Request | Success |
|---|---|---|---|
| `POST /password-reset/` | Public; reCAPTCHA when enabled (`password_reset` action) | `email`, `recaptcha_token` | `200` with the same generic response for registered and unknown addresses |
| `POST /password-reset/verify/` | Public | `email`, `code` (or `otp`) | `200` when the password-reset code is valid; the code remains required to complete the reset |
| `POST /password-reset/confirm/` | Public | `email`, `code` (or `otp`), `new_password`, and `password_confirmation` (or `confirm_password`) | `200` after applying existing password validators, consuming the code, changing the password, and revoking active sessions; no session is created |

Reset codes are purpose-specific and cannot be used for first-login
verification. Requests for unknown email addresses still receive the generic
`200` response. Incorrect, expired, exhausted, or reused codes return `400`
with a `code` validation error. Invalid/expired JWTs return `401`; throttled
requests return `429`.

For backward compatibility, `/password-reset/confirm/` also accepts an existing
legacy `token` plus optional `uid`, with `new_password` and
`password_confirmation`. Legacy tokens are consumed and revoke active sessions
like OTP resets.

The existing `/verify-email/`, `/resend-verification/`, `/otp/request/`, and
`/otp/verify/` endpoints remain separate. The first pair retains legacy email
link verification, and the latter pair remains exclusively for phone OTP.
