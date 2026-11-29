{{- define "elk.labels" -}}
app.kubernetes.io/name: {{ . }}
app.kubernetes.io/part-of: logging
{{- end }}

{{- define "elk.selector" -}}
app.kubernetes.io/name: {{ . }}
{{- end }}

{{- define "elk.containerSecurity" -}}
securityContext:
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities:
    drop: ["ALL"]
{{- end }}

{{/* The role for Filebeat: set up its template and lifecycle policy, then write filebeat-* data streams. */}}
{{- define "elk.roles" -}}
filebeat_writer:
  cluster: [monitor, manage_ilm, manage_index_templates, manage_ingest_pipelines]
  indices:
    - names: ["filebeat-*"]
      privileges: [auto_configure, create_doc, create_index, view_index_metadata, manage]
{{ end }}
