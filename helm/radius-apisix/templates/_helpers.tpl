{{- define "radius-apisix.namespace" -}}
{{- .Values.namespace | default .Release.Namespace -}}
{{- end }}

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

{{- define "radius-apisix.kafkaBroker" -}}
{{- printf "%s.%s.svc.cluster.local:%d" .Values.kafka.service.name (include "radius-apisix.namespace" .) (.Values.kafka.service.port | int) -}}
{{- end }}

{{- define "radius-apisix.freeradiusBackendImage" -}}
{{- if .Values.kafka.enabled -}}
{{- printf "%s:%s" .Values.freeradius.kafkaImage.repository .Values.freeradius.kafkaImage.tag -}}
{{- else -}}
{{- printf "%s:%s" .Values.freeradius.image.repository .Values.freeradius.image.tag -}}
{{- end -}}
{{- end }}

{{- define "radius-apisix.freeradiusProxyImage" -}}
{{- if .Values.kafka.enabled -}}
{{- printf "%s:%s" .Values.freeradius.kafkaImage.repository .Values.freeradius.kafkaImage.tag -}}
{{- else -}}
{{- printf "%s:%s" .Values.freeradius.image.repository .Values.freeradius.image.tag -}}
{{- end -}}
{{- end }}
