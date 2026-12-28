FROM temporalio/auto-setup:1.27.2@sha256:f0e58af3ce668fa7ce162f327c1785efe625cb754c0e508a37300f275981414e
COPY --from=temporalio/auto-setup:1.27.2@sha256:f0e58af3ce668fa7ce162f327c1785efe625cb754c0e508a37300f275981414e /etc/temporal/config/ /opt/pilot-template/
COPY --chmod=0555 temporal-start /temporal-start
