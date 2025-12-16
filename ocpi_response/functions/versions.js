
import { ocpiTimestamp } from './_utils.js';

export async function onRequestGet() {
    const body = {
        data: [{
            version: "2.1.1",
            // For now point to your Pages domain. After you add a custom domain, update this.
            url: "https://ocpi-response.pages.dev/ocpi/2.1.1"
        }],
        status_code: 1000,
        status_message: "OK",
        timestamp: ocpiTimestamp()
    };

    return new Response(JSON.stringify(body), {
        headers: { "content-type": "application/json", "cache-control": "no-store" }
    });
}
