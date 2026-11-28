{{/* Standard labels for a component: include "waldo.labels" (dict "name" "postgres") */}}
{{- define "waldo.labels" -}}
app.kubernetes.io/name: waldo-{{ .name }}
app.kubernetes.io/part-of: waldo
{{- end }}

{{- define "waldo.selector" -}}
app.kubernetes.io/name: waldo-{{ .name }}
{{- end }}

{{/* Pod security for the data stores: fixed non-root user, no privilege escalation. */}}
{{- define "waldo.podSecurity" -}}
securityContext:
  runAsNonRoot: true
  runAsUser: {{ .uid }}
  runAsGroup: {{ .gid }}
  fsGroup: {{ .gid }}
  seccompProfile:
    type: RuntimeDefault
{{- end }}

{{- define "waldo.containerSecurity" -}}
securityContext:
  allowPrivilegeEscalation: false
  capabilities:
    drop: ["ALL"]
{{- end }}
