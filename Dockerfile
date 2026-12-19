FROM containers.intersystems.com/intersystems/supplychainorchestrator-community:2026.1-1.7.3@sha256:b3f81d4a530251b9ed937125599b5f9c1fbde8f9b965b1a9f2098ec1febf6197
USER root
WORKDIR /tmp/packing-desk
COPY inputs.sha256 prepare.py receiving-scenarios.csv ./
COPY cloud/sample.sh /opt/packing/sample.sh
RUN bash /opt/packing/sample.sh
COPY Packing.Install.cls Packing.Receipt.cls Packing.ReceiptCube.cls Packing.Observation.cls Packing.WeatherCube.cls Packing.API.cls ./
COPY Packing.WeatherProduction.cls Packing.WeatherService.cls Packing.WeatherOperation.cls Packing.Dashboard.cls ./
COPY Packing.DispatchFact.cls Packing.DispatchCube.cls Packing.StockFact.cls Packing.StockCube.cls ./
COPY src/cls/HolidayRush/Interfaces.cls HolidayRush.Interfaces.cls
COPY desk.py decisions.py planning.py weather.py client.py install-kpis.py dashboard.html desk.css desk.js docs/mark.svg ./
COPY cloud/ /opt/packing/
RUN python3 -B /opt/packing/views.py && chown -R irisowner:irisowner /tmp/packing-desk
USER irisowner
RUN iris start IRIS quietly \
    && python3 -B /opt/packing/seed.py \
    && iris stop IRIS quietly \
    && date > "${ISC_PACKAGE_INSTALLDIR}/iris.init"
COPY --chown=irisowner:irisowner cloud/httpd-local.conf /usr/irissys/httpd/conf/httpd-local.conf
WORKDIR /home/irisowner
