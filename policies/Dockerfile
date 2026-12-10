FROM openpolicyagent/opa:1.3.0

COPY remediation.rego protected.json /policies/

EXPOSE 8181 8282

CMD ["run", "--server", "--addr=0.0.0.0:8181", "--diagnostic-addr=0.0.0.0:8282", "--log-format=json", "/policies"]