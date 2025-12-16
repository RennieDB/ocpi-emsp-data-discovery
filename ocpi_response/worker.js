// Cloudflare Worker (Modules)

// Format UTC timestamp with microseconds and +00:00 (OCPI-like)
function ocpiTimestamp(d = new Date()) {
    const iso = d.toISOString();          // e.g. 2025-12-15T17:13:15.302Z
    const base = iso.replace('Z', '');    // -> 2025-12-15T17:13:15.302
    return `${base}000+00:00`;            // -> 2025-12-15T17:13:15.302000+00:00
}

// Build a JSON response with CORS and no caching
function json(body, status = 200, extraHeaders = {}) {
    return new Response(JSON.stringify(body), {
        status,
        headers: {
            'content-type': 'application/json',
            'cache-control': 'no-store',
            'access-control-allow-origin': '*',      // public API; restrict if needed
            'access-control-allow-methods': 'GET,POST,OPTIONS',
            'access-control-allow-headers': 'content-type, authorization',
            ...extraHeaders
        }
    });
}

export default {
    async fetch(request, env, ctx) {
        const url = new URL(request.url);
        const method = request.method.toUpperCase();

        // Normalise trailing slashes so "/path/" == "/path"
        let path = url.pathname;
        if (path.length > 1 && path.endsWith('/')) path = path.slice(0, -1);

        // Handle CORS preflight
        if (method === 'OPTIONS') {
            return json({}, 204);
        }

        // --- GET /versions ---
        if (method === 'GET' && path === '/versions') {
            const body = {
                data: [
                    {
                        version: '2.1.1',
                        url: `${url.origin}/ocpi/2.1.1`
                    }
                ],
                status_code: 1000,
                status_message: 'OK',
                timestamp: ocpiTimestamp()
            };
            return json(body);
        }

        // --- GET /ocpi/2.1.1 ---
        if (method === 'GET' && path === '/ocpi/2.1.1') {
            const body = {
                data: {
                    version: '2.1.1',
                    endpoints: [
                        {
                            identifier: 'credentials',
                            url: `${url.origin}/ocpi/2.1.1/credentials`
                        }
                    ]
                },
                status_code: 1000,
                status_message: 'OK',
                timestamp: ocpiTimestamp()
            };
            return json(body);
        }

        // --- GET /ocpi/2.1.1/credentials ---
        // Minimal stub; replace fields with your actual OCPI credentials payload as needed
        if (method === 'GET' && path === '/ocpi/2.1.1/credentials') {
            const body = {
                data: {
                    // Example placeholder values
                    token: 'stub-token',
                    roles: [],           // Supply actual OCPI roles if applicable
                    party_id: 'XXX',     // e.g., your CPO/EMS party id
                    country_code: 'GB'   // ISO country code
                },
                status_code: 1000,
                status_message: 'OK',
                timestamp: ocpiTimestamp()
            };
            return json(body);
        }

        // --- POST /ocpi/2.1.1/credentials ---
        // Optional basic handler to accept posted credentials (adjust validation/logic to your needs)
        if (method === 'POST' && path === '/ocpi/2.1.1/credentials') {
            let payload = {};
            try {
                payload = await request.json();
            } catch {
                // ignore parse errors; respond with a standard OCPI error if needed
            }

            // TODO: validate/authenticate payload per OCPI spec and your integration rules
            const body = {
                data: { status: 'accepted' },
                status_code: 1000,
                status_message: 'OK',
                timestamp: ocpiTimestamp()
            };
            return json(body);
        }

        // --- 404 Not Found (OCPI style) ---
        if (method === 'GET' || method === 'POST') {
            return json(
                {
                    data: null,
                    status_code: 2001,
                    status_message: 'Not found',
                    timestamp: ocpiTimestamp()
                },
                404
            );
        }

        // --- 405 Method Not Allowed (OCPI style) ---
        return json(
            {
                data: null,
                status_code: 2002,
                status_message: 'Method not allowed',
                timestamp: ocpiTimestamp()
            },
            405
        );
    }
};
  