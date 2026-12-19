# Deployment

Deployment guidance checked **2026-10-30**. Provider quotas and free-tier details below were last checked **2026-10-29** against the linked official sources. Account checks, capacity, and terms can change. DataTwin does not provision resources or enter credentials.

## Local (recommended)

Local mode is the full-capability profile: SQLite WAL, persistent local storage, loopback binding, no account, and no external services. Use the Windows or Unix commands in the root README. Protect the OS account and data directory; files are plaintext unless the disk is encrypted.

## Containerized hosted profile

The Compose sample runs one app container behind Caddy, with persistent `/data`, a non-root user, a health check and resource caps. Supply a real hostname and secret in `.env`; do not expose the application container port. Set allowed host/origin values exactly, bootstrap the administrator interactively, and use an independent backup plan.

```sh
cp .env.example .env
# Set DATATWIN_MODE=hosted, a random DATATWIN_SECRET_KEY (32+ bytes),
# DATATWIN_HOSTNAME (DNS name),
# DATATWIN_ALLOWED_HOSTS and DATATWIN_ALLOWED_ORIGINS in .env.
docker compose -f deploy/compose.hosted.yaml up -d --build
docker compose -f deploy/compose.hosted.yaml exec datatwin python -m datatwin.cli bootstrap-admin
```

To provision a reviewer account after bootstrapping the administrator, run
`docker compose -f deploy/compose.hosted.yaml exec datatwin python -m datatwin.cli create-user`.
Both commands prompt for the password without putting it in the command history. Public registration remains disabled.

Stop with `docker compose -f deploy/compose.hosted.yaml down`; persistent app data remains in the named volume. Back it up before upgrades. Compose resource caps are examples and must be adjusted to the host.

To produce a portable multi-architecture OCI archive for an OCI-compatible runtime, use Docker Buildx after installing Docker Desktop or Buildx:

```sh
docker buildx build --platform linux/amd64,linux/arm64 --output type=oci,dest=datatwin.oci.tar -t datatwin:local .
```

This builds an image archive only. It does not start a service, upload the image, or package any user data. Docker Desktop is installed on the current Windows host, but its Linux engine did not start; the image and architecture variants have not been built or run here.

## Oracle Cloud Infrastructure Always Free (optional)

As checked on 2026-10-29, Oracle's Always Free terms list up to two AMD E2.1.Micro VMs and, for qualifying Always Free tenancies, 1,500 A1 OCPU-hours and 9,000 GB-hours per month (up to 2 OCPUs and 12 GB total continuously). Always Free accounts also have limited block-volume and object/archive storage allowances. Capacity is region-dependent and errors can occur when capacity is unavailable. Oracle may reclaim idle A1 compute after a seven-day period when CPU, network, and memory utilization remain below its published thresholds. These allocations do not promise suitability for million-row processing, production uptime, or a $0 bill if paid resources or overages are selected. Oracle's registration flow may require a mobile number and payment card; free-trial credits are temporary and do not define sustainable free hosting. Review console selections and current terms before creating anything.

Official sources: [Always Free resources](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) and [OCI Free Tier](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier.htm).

The application container targets both `linux/amd64` and `linux/arm64`; architecture builds are configured but still need to be built and run on each architecture before claiming architecture-specific validation. OCI VM availability, persistent block volumes, quotas, reclamation policy, and account eligibility should be checked in the selected region. Do not attach paid resources or enable an account upgrade under a strict $0 requirement.

## Temporary public demo tunnel

Cloudflare Quick Tunnels can create a temporary random `trycloudflare.com` URL without a domain/account setup. Cloudflare explicitly positions these tunnels for testing and does not guarantee uptime; the URL is temporary. Do not use them for business processing or persistent access. A public tunnel makes the hosted app reachable, so HTTPS, authentication, strong secrets, patching, and restricted test data are still required. See [Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/).

## No-bill checklist

- Keep the local profile local when you must guarantee no cloud charge.
- Check the cloud account type, resource SKU/shape, region, quotas, and whether the resource is Always Free before creating it.
- Do not upgrade from a free trial; do not select paid compute, storage, backup, IP, logging, or network resources.
- Treat budget alerts as alerts, not hard spend caps. Review usage and remove resources manually if any paid allocation is selected.
- Keep persistent uploads, SQLite, results, and backups on the app's attached persistent storage; ephemeral web-service disks are not suitable.
- No high availability, autoscaling, SLA, or guaranteed free capacity is provided by this single-node design.
