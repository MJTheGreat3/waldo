{{/* Standard labels for a component: include "waldo.labels" (dict "name" "postgres") */}}
{{- define "waldo.labels" -}}
app.kubernetes.io/name: waldo-{{ .name }}
app.kubernetes.io/part-of: waldo
{{- end }}

{{- define "waldo.selector" -}}
app.kubernetes.io/name: waldo-{{ .name }}
{{- end }}

{{/* Pod security for the data stores and frontend: fixed non-root user. */}}
{{- define "waldo.podSecurity" -}}
securityContext:
  runAsNonRoot: true
  runAsUser: {{ .uid }}
  runAsGroup: {{ .gid }}
  fsGroup: {{ .gid }}
  seccompProfile:
    type: RuntimeDefault
{{- end }}

{{/* Read-only root: anything a container writes goes to a volume (data or /tmp). */}}
{{- define "waldo.containerSecurity" -}}
securityContext:
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities:
    drop: ["ALL"]
{{- end }}

{{/* Hardened pod for the Python services: uid 10001, read-only root, writable /tmp. */}}
{{- define "waldo.appPodSecurity" -}}
securityContext:
  runAsNonRoot: true
  runAsUser: 10001
  runAsGroup: 10001
  seccompProfile:
    type: RuntimeDefault
{{- end }}

{{- define "waldo.appContainerSecurity" -}}
securityContext:
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities:
    drop: ["ALL"]
{{- end }}

{{/* Image reference: include "waldo.image" (dict "root" $ "name" "api") */}}
{{- define "waldo.image" -}}
{{ .root.Values.image.registry }}/waldo-{{ .name }}:{{ .root.Values.image.tag }}
{{- end }}

{{/* Env shared by the Python services. */}}
{{- define "waldo.commonEnv" -}}
- name: APP_VERSION
  value: {{ .Values.image.tag | quote }}
- name: LOG_LEVEL
  value: {{ .Values.logLevel | quote }}
- name: REDIS_URL
  value: redis://waldo-redis:6379/0
- name: MATCHER_URL
  value: http://waldo-matcher:8001
{{- end }}

{{/* Egress rule to CoreDNS; a deny-all egress policy blocks name lookups. */}}
{{- define "waldo.dnsEgress" }}
- to:
    - namespaceSelector:
        matchLabels:
          kubernetes.io/metadata.name: kube-system
      podSelector:
        matchLabels:
          k8s-app: kube-dns
  ports:
    - { protocol: UDP, port: 53 }
    - { protocol: TCP, port: 53 }
{{- end }}
{{- define "waldo.peer" }}
- podSelector:
    matchLabels:
      app.kubernetes.io/name: waldo-{{ . }}
{{- end }}


{{/* The matcher container, shared by the stable matcher and the canary (ADR-011):
include "waldo.matcherContainer" (dict "root" $ "matcher" <values> "modelDir" <dir>) */}}
{{- define "waldo.matcherContainer" -}}
- name: matcher
  image: {{ include "waldo.image" (dict "root" .root "name" "matcher") }}
  imagePullPolicy: {{ .root.Values.image.pullPolicy }}
  env:
    {{- include "waldo.commonEnv" .root | nindent 4 }}
    - name: MODEL_DIR
      value: {{ .modelDir | quote }}
  ports:
    - containerPort: 8001
  # Readiness waits for the model; liveness only checks the process. The image holds the
  # models; MODEL_DIR picks the one this container serves, with its manifest (ADR-011).
  # A matcher at its CPU limit answers probes slowly. Unready, the HPA stops counting
  # it and the ReplicaSet removes it first on a scale-down; failing liveness would
  # restart it. So both tolerate 30 s of slow answers (timeout 5 s x 6) before acting,
  # and the matcher sheds excess load itself (INFERENCE_QUEUE, app/admission.py).
  readinessProbe:
    httpGet: { path: /ready, port: 8001 }
    periodSeconds: 5
    timeoutSeconds: 5
    failureThreshold: 6
  lifecycle:
    preStop:
      sleep: { seconds: {{ .root.Values.shutdownDelaySeconds }} }
  livenessProbe:
    httpGet: { path: /health, port: 8001 }
    initialDelaySeconds: 10
    periodSeconds: 10
    timeoutSeconds: 5
    failureThreshold: 6
  {{- include "waldo.appContainerSecurity" . | nindent 2 }}
  resources: {{- toYaml .matcher.resources | nindent 4 }}
  volumeMounts:
    - { name: tmp, mountPath: /tmp }
{{- end }}
