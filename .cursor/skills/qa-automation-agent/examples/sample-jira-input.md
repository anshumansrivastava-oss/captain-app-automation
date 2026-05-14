# Aadhaar CPV Onboarding Verification

Description:
Validate that LMA onboarding can verify Aadhaar and CPV status before allowing a sales dashboard user to proceed to the next onboarding step.

Acceptance Criteria:
- User with a valid token can submit Aadhaar verification details.
- API rejects missing Aadhaar reference identifiers.
- API rejects requests when CPV status is not complete.
- Response includes a clear verification status and message.
- Duplicate submissions do not create duplicate verification records.

API Details:
- POST /lma/onboarding/aadhaar/verify
- GET /lma/onboarding/{leadId}/cpv/status

Edge Cases:
- Expired token
- Invalid Aadhaar reference
- Duplicate lead ID
- CPV status pending
- Null or empty mandatory fields
