FROM temporalio/auto-setup:1.27.2
COPY --from=temporalio/auto-setup:1.27.2 /etc/temporal/config/ /opt/pilot-template/
