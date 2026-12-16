import { Radio, RadioGroup, makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import {
  HealthIndicator,
  NODE_TYPES,
  NodeTypeIcon,
  type HealthState,
} from "../../../../design-system";
import { HEALTH_LABEL } from "../../../map/strings";
import { HEALTHS } from "../../../map/types";
import { MAP_HOME_STRINGS as S } from "./strings";

/** Layer choice -> the single-valued `node_type` map filter ("" shows everything). */
export const LAYER_FILTERS = {
  all: "",
  agent: "agent",
  model: "model",
  tool: "tool",
  source: "source",
} as const;
export type LayerKey = keyof typeof LAYER_FILTERS;
export const LAYER_KEYS = Object.keys(LAYER_FILTERS) as readonly LayerKey[];

/** The layer whose filter value is `nodeType`; an unrecognised value reads as "everything". */
export function layerOf(nodeType: string): LayerKey {
  return LAYER_KEYS.find((key) => LAYER_FILTERS[key] === nodeType) ?? "all";
}

const useStyles = makeStyles({
  root: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "center",
    columnGap: tokens.spacingHorizontalXL,
    rowGap: tokens.spacingVerticalS,
  },
  group: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "center",
    columnGap: tokens.spacingHorizontalM,
  },
  label: { fontSize: tokens.fontSizeBase200, color: tokens.colorNeutralForeground2 },
});

export interface EstateLegendProps {
  readonly nodeType: string;
  readonly onLayer: (nodeType: string) => void;
}

/**
 * Map layers (one `node_type` filter in the URL, shared with the table) and the legend: node
 * shapes and health, each with words so colour is never the only signal. Layers live on the home
 * only, never in the shell.
 */
export function EstateLegend({ nodeType, onLayer }: EstateLegendProps): ReactElement {
  const styles = useStyles();
  return (
    <div className={styles.root} data-testid="estate-legend">
      <RadioGroup
        layout="horizontal"
        aria-label={S.layersLegend}
        value={layerOf(nodeType)}
        onChange={(_event, data) => onLayer(LAYER_FILTERS[data.value as LayerKey])}
      >
        {LAYER_KEYS.map((key) => (
          <Radio key={key} value={key} label={S.layers[key]} />
        ))}
      </RadioGroup>
      <div className={styles.group} role="group" aria-label={S.legendHeading}>
        {NODE_TYPES.map((type) => (
          <NodeTypeIcon key={type} type={type} showLabel />
        ))}
      </div>
      <div className={styles.group} role="group" aria-label={S.legendHealth}>
        {HEALTHS.map((health) => (
          <HealthIndicator
            key={health}
            state={health as HealthState}
            label={HEALTH_LABEL[health]}
          />
        ))}
      </div>
    </div>
  );
}
