# Safe Streaming App Skeleton

A policy-safe starter app for a streaming platform backend + simple UI.

## Included features

- Registration and login endpoints
- Basic age-verification gate on login
- Content upload endpoint (stored locally)
- Search endpoint
- Moderation flag endpoint
- Billing checkout placeholder endpoint

## Quick start

```bash
cd safe_streaming_app
python3 app.py
```

Then open http://localhost:5000.

## Security notes

This is intentionally a skeleton. Before production:

- Hash passwords (e.g., Argon2/Bcrypt)
- Add robust auth/session handling and CSRF protections
- Use managed object storage + signed URLs
- Integrate a real moderation service
- Integrate real billing via Stripe/Adyen/etc.
