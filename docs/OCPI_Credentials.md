# OCPI 2.1.1 – Section 7: Credentials (Authorisation) Module

## Overview

The Credentials module manages the authorisation and registration process between parties (CPOs and eMSPs) in OCPI. It defines how systems exchange tokens and endpoint information to establish secure communication.

---

## 7.1 Interfaces and Endpoints

| Method  | Description                                                                 |
|---------|-----------------------------------------------------------------------------|
| GET     | Retrieves the credentials object to access the server’s platform.            |
| POST    | Registers the client by providing credentials to the server.                 |
| PUT     | Updates credentials and endpoint information.                                |
| DELETE  | Unregisters the client, invalidating credentials.                            |

**Example endpoints:**

- `/ocpi/cpo/2.0/credentials`
- `/ocpi/emsp/2.0/credentials`

---

## 7.2 Credentials Object

| Property         | Type            | Description                                                      |
|------------------|-----------------|------------------------------------------------------------------|
| token            | string(64)      | Token for authenticating in your system.                         |
| url              | URL             | URL to your API versions endpoint.                               |
| business_details | BusinessDetails | Details of this party (name, logo, website).                     |
| party_id         | string(3)       | CPO or eMSP ID (ISO 15118 standard).                             |
| country_code     | string(2)       | Country code (ISO 3166-1 alpha-2).                               |

**Example:**

```json
{
  "url": "https://example.com/ocpi/cpo/versions/",
  "token": "ebf3b399-779f-4497-9b9d-ac6ad3cc44d2",
  "party_id": "EXA",
  "country_code": "NL",
  "business_details": {
    "name": "Example Operator",
    "logo": {
      "url": "https://example.com/img/logo.jpg",
      "thumbnail": "https://example.com/img/logo_thumb.jpg",
      "category": "OPERATOR",
      "type": "jpeg",
      "width": 512,
      "height": 512
    },
    "website": "http://example.com"
  }
}
```

---

## Notes for Implementation

- All requests must use the `Authorization` header with the provided token.
- Registration and updates are always initiated by the client.
- Unregistration (DELETE) ends all automated communication.

---

## Why this format?

- Markdown is readable in VS Code and works well with Copilot.
- Mermaid diagrams are natively supported in VS Code Markdown preview.
- JSON examples and tables provide clear, developer-friendly reference.
