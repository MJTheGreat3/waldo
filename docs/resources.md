# Resource use and the reduced-resource profile

NFR-016 asks for documented minimum resources and a reduced-resource profile. These numbers are from the server Mac on 2026-11-29, with the P1 skeletons deployed and idle.

## Measured

| What | Memory |
| --- | --- |
| api | 50 MiB |
| matcher (stub model) | 38 MiB |
| worker | 30 MiB |
| frontend | 6 MiB |
| Postgres | 21 MiB |
| Redis | 6 MiB |
| SeaweedFS | 127 MiB |
| **Waldo total** | **about 280 MiB** |
| Kubernetes system pods | about 470 MiB |
| kind node in total | about 1.7 GiB |
| Jenkins (native) | about 290 MiB |

Working-set memory per container, read with `crictl stats` on the kind node; there is no metrics-server in the cluster. The matcher will grow when the real ONNX model arrives in P3, and ELK in P5 is the biggest addition (Elasticsearch alone is capped at a 512 MB heap).

## Profiles

| | Default | Small |
| --- | --- | --- |
| Values | `values.yaml` | `values.yaml` + `values-small.yaml` |
| Colima | 6 CPUs, 10 GB | 4 CPUs, 6 GB |
| Sum of memory limits | about 2 GiB | about 1.3 GiB |
| ELK | runs in the cluster (P5) | leave it out, read logs with `kubectl logs` |
| Suitable host | 16 GB Mac (the server) | 8 GB laptop |

The small profile lowers requests and limits to two to four times the measured usage. With it installed in a separate namespace, all seven pods became ready with no restarts or OOM kills, using about 230 MiB.

### Using the small profile

Through the pipeline's Ansible role:

```
ansible-playbook site.yml -e dockerhub_user=<user> -e image_tag=<tag> -e helm_profile=small
```

Or with Helm directly:

```
helm upgrade --install waldo deploy/helm/waldo -n waldo --create-namespace \
  -f deploy/helm/waldo/values-small.yaml \
  --set image.registry=<user> --set image.tag=<tag>
```

Size Colima to match before creating the cluster:

```
colima start --cpu 4 --memory 6 --vm-type vz --mount-type virtiofs
```

For local work without Kubernetes, `make up` (docker compose) runs the same seven containers with no Kubernetes overhead.
