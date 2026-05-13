{{- define "radius-apisix.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "radius-apisix.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}

{{- define "radius-apisix.redisHost" -}}
{{- printf "redis.%s.svc.cluster.local" .Release.Namespace }}
{{- end }}

{{- define "radius-apisix.imagePullSecrets" -}}
{{- with .Values.global.imagePullSecrets }}
{{- if gt (len .) 0 }}
imagePullSecrets:
{{- toYaml . | nindent 2 }}
{{- end }}
{{- end }}
{{- end }}

{{- define "radius-apisix.apisixDnsPolicy" -}}
{{- if .Values.apisix.dnsPolicy }}{{ .Values.apisix.dnsPolicy }}{{- else if .Values.apisix.hostNetwork }}ClusterFirstWithHostNet{{- else }}ClusterFirst{{- end }}
{{- end }}
