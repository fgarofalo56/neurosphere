import { createQueryHook } from "../../api/index.js";
import { CUSTOMER_METRICS_PATH, domainMetricsPath } from "./paths";
import type { CustomerProductMetrics, DomainProductMetrics } from "./types";

export interface DomainMetricsParams {
  readonly domainId: string;
}

export const useDomainMetrics = createQueryHook<DomainMetricsParams, DomainProductMetrics>({
  key: "product-metrics-domain",
  fetcher: (client, p, signal) =>
    client.get<DomainProductMetrics>(domainMetricsPath(p.domainId), undefined, signal),
});

export const useCustomerMetrics = createQueryHook<Record<string, never>, CustomerProductMetrics>({
  key: "product-metrics-customer",
  fetcher: (client, _p, signal) =>
    client.get<CustomerProductMetrics>(CUSTOMER_METRICS_PATH, undefined, signal),
});
