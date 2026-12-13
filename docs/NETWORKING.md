# Private server-to-server communication

Use the existing host Tailscale clients. Bind the backend's Docker host port specifically
to its Tailscale IPv4 address, with a random file-backed bearer key held only by the
existing admin server and backend. Local development binds loopback. No new domain,
Cloudflare tunnel, public endpoint, sidecar, Serve handler, or networking change is needed.

HTTP over this node-to-node connection is carried within Tailscale's end-to-end encrypted
WireGuard transport. This relies on trusted hosts and the existing tailnet access policy;
it is not HTTP over a public or ordinary LAN listener. Do not replace the tailnet origin
with a public/LAN URL or disable TLS verification when an HTTPS origin is used. Review
application-layer TLS separately if it becomes a requirement.

The API requires bearer authentication even on the tailnet. Runtime configuration rejects
wildcard, public, and ordinary LAN bind IPs. Compose defaults to `127.0.0.1` and never
uses Docker's implicit all-interface port publishing. For a future authorized deployment,
record the private IP/port and allowed admin-node identity in protected host configuration.
Tailnet grants should be reviewed for minimum access; this phase does not modify them.

The existing admin role is a separate Python/FastAPI container on the website host.
Integration belongs in that server process; browser JavaScript never calls the backend.
The admin API key and origin belong in protected server configuration. Facebook credentials
remain exclusively on the backend host and are not copied to the admin host.

Feasibility validation originates inside the existing admin container. A temporary backend
uses restart disabled and a private binding. Probes check anonymous liveness, 401 without
a key, and authenticated readiness. The temporary key is sent over encrypted standard
input without writing it into the admin application or placing it on command lines.
Remove the temporary listener afterward. Private operational results remain outside Git.

References: [Tailscale encryption](https://tailscale.com/docs/concepts/tailscale-encryption)
and [Docker private publishing guidance](https://tailscale.com/docs/solutions/host-private-server-docker).
