{{- define "mon.labels" -}}
app.kubernetes.io/name: {{ . }}
app.kubernetes.io/part-of: monitoring
{{- end }}

{{- define "mon.selector" -}}
app.kubernetes.io/name: {{ . }}
{{- end }}

{{/* Non-root pod with a read-only root; anything written goes to an emptyDir. */}}
{{- define "mon.podSecurity" -}}
securityContext:
  runAsNonRoot: true
  runAsUser: {{ .uid }}
  runAsGroup: {{ .uid }}
  fsGroup: {{ .uid }}
  seccompProfile:
    type: RuntimeDefault
{{- end }}

{{- define "mon.containerSecurity" -}}
securityContext:
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities:
    drop: ["ALL"]
{{- end }}
