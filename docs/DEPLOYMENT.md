# Deployment: AWS EC2 + Docker Compose + Tailscale Funnel

The live system is the same Compose stack as local, on one EC2 instance.

| Item | Value |
|---|---|
| Region / instance | ap-southeast-2 (Sydney), m7i-flex.large (2 vCPU, 8 GB), Ubuntu 24.04, 60 GB gp3 |
| Firewall | Security group `claimwise-sg`: SSH (22) from one IP only. No other inbound port. |
| Public URL | Tailscale Funnel to the loopback-only gateway: `https://claimwise.<tailnet>.ts.net` (outbound-only connection) |
| Tags | `Project=claimwise` on every resource |
| Memory | 4 GB swap file; `mem_limit` per service in Compose |

## Steps

1. Launch the instance with the key pair and the SSH-only security group; tag `Project=claimwise`.
2. Install Docker. Disable the containerd image store before the first pull (`/etc/docker/daemon.json`: `{"features":{"containerd-snapshotter":false}}`), because cAdvisor cannot see containers with it.
3. Add swap: `fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile`, and an `/etc/fstab` entry.
4. Copy the repo and the PDFs, and create `.env` on the server (`scp .env`); the Groq keys never enter the repo.
5. `docker compose up --build -d`, then ingest the dataset (see README).
6. Install Tailscale on the host: `tailscale up --hostname claimwise`, approve the machine, enable Funnel for the tailnet, then `tailscale funnel --bg 8080`. `tailscaled` is enabled at boot, so the URL survives a stop and start.

## Cost control

- Billed by instance time, not by request: about 3 USD a day for the instance and disk, from the 100 USD credit. A budget alert is configured on the account.
- Stop (not terminate) the instance when not working: compute billing stops, the disk (a few cents a day) remains. After a start the public IP changes, but the Funnel URL does not.

## Teardown after marking

Run in AWS CloudShell. It removes every resource tagged `Project=claimwise`.

```bash
R=ap-southeast-2
IDS=$(aws ec2 describe-instances --region $R --filters Name=tag:Project,Values=claimwise Name=instance-state-name,Values=pending,running,stopping,stopped --query "Reservations[].Instances[].InstanceId" --output text)
[ -n "$IDS" ] && aws ec2 terminate-instances --region $R --instance-ids $IDS && aws ec2 wait instance-terminated --region $R --instance-ids $IDS
for v in $(aws ec2 describe-volumes --region $R --filters Name=tag:Project,Values=claimwise --query "Volumes[].VolumeId" --output text); do aws ec2 delete-volume --region $R --volume-id $v; done
for s in $(aws ec2 describe-snapshots --region $R --owner-ids self --filters Name=tag:Project,Values=claimwise --query "Snapshots[].SnapshotId" --output text); do aws ec2 delete-snapshot --region $R --snapshot-id $s; done
for a in $(aws ec2 describe-addresses --region $R --query "Addresses[].AllocationId" --output text); do aws ec2 release-address --region $R --allocation-id $a; done
aws ec2 delete-key-pair --region $R --key-name claimwise-key
aws ec2 delete-security-group --region $R --group-name claimwise-sg
aws resourcegroupstaggingapi get-resources --region $R --tag-filters Key=Project,Values=claimwise --query "ResourceTagMappingList[].ResourceARN"
```

Then remove the machine from the Tailscale admin console, delete the local key file, and check Billing the next day.

## Access protection

- **Uploads:** `/ingest` needs the upload password (basic auth), accepts PDFs only (checked by file signature), at most 20 MB, and is rate limited per client IP (2 requests/s, burst 10, `INGEST_RATE_PER_S` and `INGEST_RATE_BURST`). At most 5 uploaded documents are kept at once (a sixth is refused with `409 upload_limit`); the five policies do not count. An upload is removed with the same password (`DELETE /ingest/documents/{doc_id}`), which deletes its chunks and its kept PDF; the policies cannot be deleted.
- **Grafana:** anonymous access is off. `admin` uses `GRAFANA_ADMIN_PASSWORD`; the marker gets the read-only `viewer` account created with `./scripts/grafana_viewer.sh <password>` on the server.
- **Network:** the gateway listens on loopback only; the public URL is Tailscale Funnel.
