import { Button, Dropdown, Field, Option, makeStyles, tokens } from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { EmptyStateWithNext, humanizeId } from "../../../design-system";
import { useEntityList } from "../explorerHooks";
import type { CatalogEntityView, EntityTypeName } from "../explorerTypes";
import { CATALOG_EXPLORER_ROUTE } from "../paths";
import type { RegistrationExtras, ScopeDeclaration, ScopeRelation } from "./fields";
import { REGISTRATION_STRINGS } from "./strings";

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalS },
  row: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "flex-end",
    columnGap: tokens.spacingHorizontalS,
  },
});

function nameOf(entity: CatalogEntityView): string {
  return entity.display_name ?? humanizeId(entity.id);
}

/** Active entities of one type in the domain, first pages only (the list route is cursor-paged). */
function useActiveEntities(domain: string, entityType: EntityTypeName) {
  const list = useEntityList({ domain, entityType, lifecycle: "active" }, true);
  const items = (list.data?.pages ?? []).flatMap((page) => page.items);
  return { list, items };
}

export interface ExtrasProps {
  readonly domain: string;
  readonly extras: RegistrationExtras;
  readonly onChange: (next: RegistrationExtras) => void;
}

export function OwnerPicker({ domain, extras, onChange }: ExtrasProps): ReactElement {
  const S = REGISTRATION_STRINGS.owner;
  const { list, items } = useActiveEntities(domain, "owner");
  const none = "";
  return (
    <Field
      label={S.label}
      hint={S.hint}
      validationState={list.isError ? "error" : "none"}
      validationMessage={list.isError ? S.failed : undefined}
    >
      <Dropdown
        data-testid="owner-picker"
        placeholder={S.none}
        value={extras.ownerId === "" ? "" : extras.ownerLabel}
        selectedOptions={[extras.ownerId]}
        onOptionSelect={(_e, d) => {
          const id = d.optionValue ?? none;
          const found = items.find((o) => o.id === id);
          onChange({
            ...extras,
            ownerId: id,
            ownerLabel: found === undefined ? "" : nameOf(found),
          });
        }}
      >
        <Option value={none}>{S.none}</Option>
        {items.map((owner) => (
          <Option key={owner.id} value={owner.id} text={nameOf(owner)}>
            {nameOf(owner)}
          </Option>
        ))}
      </Dropdown>
      {list.isSuccess && items.length === 0 ? (
        <EmptyStateWithNext
          title={S.empty}
          next={{ label: S.emptyNext, to: `/${CATALOG_EXPLORER_ROUTE}` }}
          testId="owner-picker-empty"
        />
      ) : null}
    </Field>
  );
}

export function ScopePicker({ domain, extras, onChange }: ExtrasProps): ReactElement {
  const S = REGISTRATION_STRINGS.scopes;
  const styles = useStyles();
  const { list, items } = useActiveEntities(domain, "grounding_source");
  const [targetId, setTargetId] = useState("");
  const [relation, setRelation] = useState<ScopeRelation>("reads");
  const target = items.find((s) => s.id === targetId);
  const duplicate = extras.scopes.some((s) => s.targetId === targetId && s.relation === relation);

  const add = (): void => {
    if (target === undefined || duplicate) return;
    const next: ScopeDeclaration = { targetId, relation, label: nameOf(target) };
    onChange({ ...extras, scopes: [...extras.scopes, next] });
    setTargetId("");
  };
  const remove = (scope: ScopeDeclaration): void =>
    onChange({
      ...extras,
      scopes: extras.scopes.filter(
        (s) => !(s.targetId === scope.targetId && s.relation === scope.relation),
      ),
    });

  return (
    <fieldset className={styles.stack} data-testid="scope-picker">
      <legend>{S.title}</legend>
      <p>{S.hint}</p>
      <div className={styles.row}>
        <Field
          label={S.sourceLabel}
          validationState={list.isError ? "error" : "none"}
          validationMessage={list.isError ? S.failed : undefined}
        >
          <Dropdown
            data-testid="scope-source"
            placeholder={S.choose}
            value={target === undefined ? "" : nameOf(target)}
            selectedOptions={targetId === "" ? [] : [targetId]}
            onOptionSelect={(_e, d) => setTargetId(d.optionValue ?? "")}
          >
            {items.map((source) => (
              <Option key={source.id} value={source.id} text={nameOf(source)}>
                {nameOf(source)}
              </Option>
            ))}
          </Dropdown>
        </Field>
        <Field label={S.accessLabel}>
          <Dropdown
            data-testid="scope-access"
            value={relation === "reads" ? S.reads : S.writes}
            selectedOptions={[relation]}
            onOptionSelect={(_e, d) => setRelation(d.optionValue === "writes" ? "writes" : "reads")}
          >
            <Option value="reads">{S.reads}</Option>
            <Option value="writes">{S.writes}</Option>
          </Dropdown>
        </Field>
        <Button data-testid="scope-add" disabled={target === undefined || duplicate} onClick={add}>
          {S.add}
        </Button>
      </div>
      {list.hasNextPage ? (
        <Button onClick={() => void list.fetchNextPage()} disabled={list.isFetchingNextPage}>
          {S.loadMore}
        </Button>
      ) : null}
      {list.isSuccess && items.length === 0 ? (
        <EmptyStateWithNext
          title={S.empty}
          next={{ label: S.emptyNext, to: `/${CATALOG_EXPLORER_ROUTE}` }}
          testId="scope-picker-empty"
        />
      ) : null}
      {extras.scopes.length === 0 ? (
        <p data-testid="scope-none">{S.none}</p>
      ) : (
        <ul data-testid="scope-list">
          {extras.scopes.map((scope) => (
            <li key={`${scope.relation}:${scope.targetId}`} data-testid="scope-item">
              {scope.relation === "reads" ? S.reads : S.writes}: {scope.label}{" "}
              <Button size="small" onClick={() => remove(scope)}>
                {S.remove} {scope.label}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </fieldset>
  );
}
