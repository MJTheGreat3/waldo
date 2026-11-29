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
