# backstage: code quality report

Commit [`3e7b88dd5439`](https://github.com/backstage/backstage/tree/3e7b88dd5439be33672b146831f49c8d5a98b3da) (2026-11-27). History window 2025-11-27 → 2026-11-27.

4722 files · 308,804 lines of code · 45 modules · 14,333 file dependencies · 5525 commits analysed (1507 bug fixes, 1249 AI-marked).

Issues are ranked by **pain**: the number of commits in the window that touched the code you would change to fix the issue, weighted by severity. Code nobody changes ranks low, however messy it is. The top list keeps a mix of problem types (at most 4 of one kind).

## Architecture at a glance

- **typescript**: 45 modules, 306 module dependencies; 30 modules sit in one dependency cycle; 23 module pairs depend on each other; foundation: none.

## Fix first (top 10)

### 1. typescript/packages/frontend ⇄ typescript/plugins/app: mutual dependency, 14× hidden coupling

Pain **58.63** (67 commits) · tangle · 19 files · modules: typescript/packages/frontend, typescript/plugins/app

> **Assessment** (claude-opus-5-5): The framework packages (frontend-defaults, frontend-dev-utils) import the concrete `@backstage/plugin-app` default export, while plugins/app depends on framework packages through 62 references. The result is a cycle that only 2 references hold together. Separately, plugins/app/src/extensions/components.tsx co-changes with PageBlueprint.tsx (16×), PageLayout.tsx (8×), ReactRouterV6PageRouter.tsx (6×) and useRouteMatches.ts (5×, confidence 1.0). This shows that the swappable PageLayout's implementation is maintained in lockstep with contracts defined in frontend-plugin-api. With 67 commits in the window, this area is active and worth fixing.
>
> **Suggested fix:** Make createApp/createDevApp take the app plugin as an injected feature, supplied by a thin wrapper package or by the caller's `features` option, so frontend-defaults no longer imports `@backstage/plugin-app`. Move the shared tab/sub-page shape that PageBlueprint and the PageLayout implementation both encode into one exported type in frontend-plugin-api that components.tsx consumes.

> - frontend-defaults' createApp directly imports the concrete app plugin, creating the framework→plugin edge of the cycle. ([createApp.tsx:47-47](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-defaults/src/createApp.tsx#L47))
> - frontend-dev-utils also imports the concrete app plugin alongside createApp, forming the second cyclic reference. ([createDevApp.tsx:22-22](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-dev-utils/src/createDevApp.tsx#L22))
> - components.tsx implements the swappable PageLayout defined in frontend-plugin-api, so changes to that contract ripple into plugins/app. ([components.tsx:20-23](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/app/src/extensions/components.tsx#L20-L23))
> - PageBlueprint defines a sub-page shape (path, label, icon) that parallels PageLayoutTab, so the tab model is duplicated across files. ([PageBlueprint.tsx:55-66](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-plugin-api/src/blueprints/PageBlueprint.tsx#L55-L66))

- **typescript/packages/frontend and typescript/plugins/app depend on each other; removing the 2 reference(s) typescript/packages/frontend → typescript/plugins/app breaks the cycle**
  - refs_to_cut: 2; refs_other_direction: 62; cut: typescript/packages/frontend → typescript/plugins/app; suggestion: move or invert the 2 reference(s) from typescript/packages/frontend to typescript/plugins/app
  - [packages/frontend-defaults/src/createApp.tsx:47](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-defaults/src/createApp.tsx#L47): depends on src/index.ts
  - [packages/frontend-dev-utils/src/createDevApp.tsx:22](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-dev-utils/src/createDevApp.tsx#L22): depends on src/index.ts
- **blueprints/PageBlueprint.tsx and extensions/components.tsx changed together in 16 commits without a direct dependency**
  - cochanges: 16; confidence: 0.516; commits_a: 45; commits_b: 31; cross_stack: False
  - [packages/frontend-plugin-api/src/blueprints/PageBlueprint.tsx:55](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-plugin-api/src/blueprints/PageBlueprint.tsx#L55-L66): changed together 16×
  - [plugins/app/src/extensions/components.tsx:1](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/app/src/extensions/components.tsx#L1-L40): changed together 16×
- **components/PageLayout.tsx and extensions/components.tsx changed together in 8 commits without a direct dependency**
  - cochanges: 8; confidence: 0.727; commits_a: 11; commits_b: 31; cross_stack: False
  - [packages/frontend-plugin-api/src/components/PageLayout.tsx:25](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-plugin-api/src/components/PageLayout.tsx#L25-L30): changed together 8×
  - [plugins/app/src/extensions/components.tsx:1](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/app/src/extensions/components.tsx#L1-L40): changed together 8×
- … and 12 more findings

### 2. typescript/packages/backend ⇄ typescript/packages/connections: mutual dependency

Pain **50.0** (50 commits) · tangle · 1 files · modules: typescript/packages/backend, typescript/packages/connections

> **Assessment** (claude-opus-5-5): `DefaultConnectionsService` in packages/connections-node imports `LoggerService` and `RootConfigService` from `@backstage/backend-plugin-api`, which closes a cycle with the backend group. The backend side holds 4 references into connections. Only 1 reference runs from connections to backend, so this is a cheap cut, and with 50 commits in the window the tangle couples two actively changing areas.
>
> **Suggested fix:** Have `DefaultConnectionsService` accept narrow, locally defined logger and config interfaces that the backend services satisfy structurally, which removes the import from `@backstage/backend-plugin-api`. Alternatively, have the backend wire its `LoggerService`/`RootConfigService` in at construction time.

> - The single cycle-forming reference is the import of backend service types into DefaultConnectionsService. ([DefaultConnectionsService.ts:17-19](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/connections-node/src/DefaultConnectionsService.ts#L17-L19))
> - The imported backend symbols are logging and root configuration service contracts. ([DefaultConnectionsService.ts:17-18](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/connections-node/src/DefaultConnectionsService.ts#L17-L18))
> - Connection typing itself is defined on the connections side, so the backend import is only needed for infrastructure services. ([DefaultConnectionsService.ts:33-35](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/connections-node/src/DefaultConnectionsService.ts#L33-L35))

- **typescript/packages/connections and typescript/packages/backend depend on each other; removing the 1 reference(s) typescript/packages/connections → typescript/packages/backend breaks the cycle**
  - refs_to_cut: 1; refs_other_direction: 4; cut: typescript/packages/connections → typescript/packages/backend; suggestion: move or invert the 1 reference(s) from typescript/packages/connections to typescript/packages/backend
  - [packages/connections-node/src/DefaultConnectionsService.ts:19](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/connections-node/src/DefaultConnectionsService.ts#L19): depends on src/index.ts

### 3. typescript/packages/catalog ⇄ typescript/plugins/catalog: mutual dependency, 3× hidden coupling

Pain **46.86** (47 commits) · tangle · 7 files · modules: typescript/packages/catalog, typescript/plugins/catalog

> **Assessment** (claude-opus-5-5): `packages/catalog-client` is a low-level package, yet it reaches back into the catalog plugins in 4 places. `CatalogClient.ts` imports `AnalyzeLocation*` types from `@backstage/plugin-catalog-common`, and the in-memory test client uses the backend's `stitcher/buildEntitySearch`. Together these create a cycle against 247 references in the other direction. Separately, `CatalogClient` encodes the query-string wire format by hand, and `parseEntityQuery.ts` in the backend decodes it, which is why the two changed together in 5 commits without any shared code; with 47 commits in the window, this coupling is worth fixing.
>
> **Suggested fix:** Move `AnalyzeLocationRequest`/`AnalyzeLocationResponse` and the entity-search building logic used by `InMemoryCatalogClient` into `catalog-client` (or a lower common package such as `catalog-model`), and have the plugins import them from there. Then extract the `orderField`/filter query-parameter encoding into a shared helper that both `CatalogClient` and `parseEntityQuery.ts` use.

> - The client package imports types from a plugin package, which is one of the 4 back-references forming the cycle. ([CatalogClient.ts:64-66](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/catalog-client/src/CatalogClient.ts#L64-L66))
> - `CatalogClient` hand-encodes the `orderField` query-parameter format, which the backend must parse in matching form; this explains the hidden co-change with `parseEntityQuery.ts`. ([CatalogClient.ts:343-347](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/catalog-client/src/CatalogClient.ts#L343-L347))
> - A second, different order encoding is built inline for `getEntities`, so wire-format knowledge is scattered across the client. ([CatalogClient.ts:207-212](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/catalog-client/src/CatalogClient.ts#L207-L212))
> - Query-predicate validation is duplicated inside the client rather than living with a shared contract. ([CatalogClient.ts:405-411](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/catalog-client/src/CatalogClient.ts#L405-L411))

- **typescript/packages/catalog and typescript/plugins/catalog depend on each other; removing the 4 reference(s) typescript/packages/catalog → typescript/plugins/catalog breaks the cycle**
  - refs_to_cut: 4; refs_other_direction: 247; cut: typescript/packages/catalog → typescript/plugins/catalog; suggestion: move or invert the 4 reference(s) from typescript/packages/catalog to typescript/plugins/catalog
  - [packages/catalog-client/src/CatalogClient.ts:66](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/catalog-client/src/CatalogClient.ts#L66): depends on src/index.ts
  - [packages/catalog-client/src/testUtils/InMemoryCatalogClient.ts:60](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/catalog-client/src/testUtils/InMemoryCatalogClient.ts#L60): depends on stitcher/buildEntitySearch.ts
  - [packages/catalog-client/src/testUtils/InMemoryCatalogClient.ts:64](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/catalog-client/src/testUtils/InMemoryCatalogClient.ts#L64): depends on src/index.ts
- **kinds/AiResourceEntityV1alpha1.ts and src/module.ts changed together in 6 commits without a direct dependency**
  - cochanges: 6; confidence: 0.857; commits_a: 16; commits_b: 7; cross_stack: False
  - [packages/catalog-model/src/kinds/AiResourceEntityV1alpha1.ts:40](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/catalog-model/src/kinds/AiResourceEntityV1alpha1.ts#L40-L49): changed together 6×
  - [plugins/catalog-backend-module-ai-model/src/module.ts:1](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/catalog-backend-module-ai-model/src/module.ts#L1-L26): changed together 6×
- **kinds/AiResourceEntityV1alpha1.ts and src/index.ts changed together in 5 commits without a direct dependency**
  - cochanges: 5; confidence: 1.0; commits_a: 16; commits_b: 5; cross_stack: False
  - [packages/catalog-model/src/kinds/AiResourceEntityV1alpha1.ts:40](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/catalog-model/src/kinds/AiResourceEntityV1alpha1.ts#L40-L49): changed together 5×
  - [plugins/catalog-backend-module-ai-model/src/index.ts:1](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/catalog-backend-module-ai-model/src/index.ts#L1): changed together 5×
- … and 1 more findings

### 4. blueprints/PageBlueprint.tsx changed in 45 commits (3 bug fixes) and has 39 decision points

Pain **44.08** (45 commits) · hotspot · 1 files · modules: typescript/packages/frontend

> **Assessment** (claude-opus-5-5): PageBlueprint.tsx is a top-percentile hotspot (45 commits, 39 decision points) whose `factory` (CCN 20) resolves titles via translation API, applies config overrides, falls back to plugin metadata, collects sub-pages and emits extension data all in one generator. `PageContent` (CCN 9) also mixes sub-page selection, redirect-to-first-subpage navigation side effects and breadcrumb rendering. Each new page feature lands in these same functions, so churn and complexity keep compounding.
>
> **Suggested fix:** Extract the title/icon/route resolution in `factory` (lines 294-320) into a pure `resolvePageMetadata(params, config, node, apis)` function, and move the first-sub-page redirect effect from `PageContent` into a `useSubPageRedirect` hook.

> - The factory resolves translated titles through the translation API and throws if it is missing, mixing integration and validation into extension output. ([PageBlueprint.tsx:294-311](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-plugin-api/src/blueprints/PageBlueprint.tsx#L294-L311))
> - The factory also applies layered fallbacks from config, params and plugin metadata for title, icon and route. ([PageBlueprint.tsx:315-320](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-plugin-api/src/blueprints/PageBlueprint.tsx#L315-L320))
> - The factory conditionally yields multiple extension data items, adding further branches. ([PageBlueprint.tsx:325-350](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-plugin-api/src/blueprints/PageBlueprint.tsx#L325-L350))
> - PageContent embeds a navigation redirect side effect with a five-part condition alongside breadcrumb rendering. ([PageBlueprint.tsx:98-120](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-plugin-api/src/blueprints/PageBlueprint.tsx#L98-L120))

- **blueprints/PageBlueprint.tsx changed in 45 commits (3 bug fixes) and has 39 decision points**
  - commits: 45; bugfix_commits: 3; ai_commits: 3; authors: 5; top_author_share: 0.8; loc: 323; decision_points: 39; max_ccn: 20; commit_percentile: 0.9997; complexity_percentile: 0.9796
  - [packages/frontend-plugin-api/src/blueprints/PageBlueprint.tsx:279](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-plugin-api/src/blueprints/PageBlueprint.tsx#L279-L351): factory: cyclomatic complexity 20
  - [packages/frontend-plugin-api/src/blueprints/PageBlueprint.tsx:84](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-plugin-api/src/blueprints/PageBlueprint.tsx#L84-L124): PageContent: cyclomatic complexity 9
  - [packages/frontend-plugin-api/src/blueprints/PageBlueprint.tsx:126](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-plugin-api/src/blueprints/PageBlueprint.tsx#L126-L209): PluginPageShell: cyclomatic complexity 8

### 5. typescript/packages/core ⇄ typescript/packages/frontend: mutual dependency, hidden coupling

Pain **42.78** (45 commits) · tangle · 6 files · modules: typescript/packages/core, typescript/packages/frontend

> **Assessment** (claude-opus-5-5): The new frontend packages (frontend-defaults, frontend-app-api, frontend-plugin-api) reach into core-app-api and core-plugin-api internals via 6 relative monorepo imports that suppress the lint rule, while the core side has 38 references back, forming a cycle across 45 commits. Separately, core-compat-api's ForwardsCompatProvider implements IconsApi from frontend-plugin-api and co-changed with it 5 times, so interface changes ripple into the compat shim.
>
> **Suggested fix:** Extract AppIdentityProxy, defaultConfigLoaderSync, overrideBaseUrlConfigs and routableExtensionRenderedEvent into a shared internal package (or into the frontend side) that both core-* and frontend-* depend on, and replace the eslint-disabled relative imports with package imports.

> - frontend-defaults imports config-loading internals from core-app-api by relative path, bypassing the package boundary lint rule. ([createApp.tsx:32-35](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-defaults/src/createApp.tsx#L32-L35))
> - frontend-app-api depends on core-app-api's AppIdentityProxy implementation for its API wiring phase. ([phaseApis.tsx:41-42](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-app-api/src/wiring/phaseApis.tsx#L41-L42))
> - frontend-plugin-api's ExtensionBoundary reaches into core-plugin-api analytics internals for route tracking events. ([ExtensionBoundary.tsx:29-29](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-plugin-api/src/components/ExtensionBoundary.tsx#L29))
> - The compat provider implements the IconsApi interface defined in frontend-plugin-api, explaining the co-changes. ([ForwardsCompatProvider.tsx:95-95](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/core-compat-api/src/compatWrapper/ForwardsCompatProvider.tsx#L95))

- **typescript/packages/frontend and typescript/packages/core depend on each other; removing the 6 reference(s) typescript/packages/frontend → typescript/packages/core breaks the cycle**
  - refs_to_cut: 6; refs_other_direction: 38; cut: typescript/packages/frontend → typescript/packages/core; suggestion: move or invert the 6 reference(s) from typescript/packages/frontend to typescript/packages/core
  - [packages/frontend-defaults/src/createApp.tsx:31](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-defaults/src/createApp.tsx#L31): depends on src/index.ts
  - [packages/frontend-defaults/src/createApp.tsx:33](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-defaults/src/createApp.tsx#L33): depends on app/defaultConfigLoader.ts
  - [packages/frontend-defaults/src/createApp.tsx:35](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-defaults/src/createApp.tsx#L35): depends on app/overrideBaseUrlConfigs.ts
- **compatWrapper/ForwardsCompatProvider.tsx and definitions/IconsApi.ts changed together in 5 commits without a direct dependency**
  - cochanges: 5; confidence: 0.556; commits_a: 12; commits_b: 9; cross_stack: False
  - [packages/core-compat-api/src/compatWrapper/ForwardsCompatProvider.tsx:54](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/core-compat-api/src/compatWrapper/ForwardsCompatProvider.tsx#L54-L93): changed together 5×
  - [packages/frontend-plugin-api/src/apis/definitions/IconsApi.ts:29](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/frontend-plugin-api/src/apis/definitions/IconsApi.ts#L29-L36): changed together 5×

### 6. service/DefaultEntitiesCatalog.ts changed in 40 commits (14 bug fixes) and has 107 decision points

Pain **39.96** (40 commits) · hotspot · 1 files · modules: typescript/plugins/catalog

> **Assessment** (claude-opus-5-5): DefaultEntitiesCatalog.ts is a top hotspot (40 commits, 14 bug fixes, 107 decision points), and queryEntities alone has cyclomatic complexity 43 across ~295 lines. That one method mixes cursor parsing and normalization, filter combination, full-text search predicate construction, CTE/SQL building, and dialect-specific ordering. runOrderedEntitiesQuery (CCN 13) repeats the same two-phase SQL-plus-pagination pattern inline. The bug-fix rate suggests the tangled query construction is where defects land, so it is worth fixing.
>
> **Suggested fix:** Extract the predicate and query-construction logic from queryEntities (applyPredicates, the 'filtered' CTE builder, and the cursor/filter normalization) into a separate query-builder module, e.g. request/buildQueryEntitiesQuery.ts, that returns Knex builders. queryEntities would then only orchestrate the calls and map rows to the response.

> - queryEntities defines a nested closure that applies entity filters and full-text search predicates to arbitrary Knex queries, embedding query-building logic inside the service method. ([DefaultEntitiesCatalog.ts:432-484](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/catalog-backend/src/service/DefaultEntitiesCatalog.ts#L432-L484))
> - queryEntities first normalizes cursor state and combines the permission and request filters before any querying happens. ([DefaultEntitiesCatalog.ts:420-425](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/catalog-backend/src/service/DefaultEntitiesCatalog.ts#L420-L425))
> - queryEntities also builds the CTE inline, branching on whether a sort field drives the query through the search table. ([DefaultEntitiesCatalog.ts:491-523](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/catalog-backend/src/service/DefaultEntitiesCatalog.ts#L491-L523))
> - runOrderedEntitiesQuery mixes database-dialect branching with manual offset/limit pagination arithmetic. ([DefaultEntitiesCatalog.ts:243-298](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/catalog-backend/src/service/DefaultEntitiesCatalog.ts#L243-L298))

- **service/DefaultEntitiesCatalog.ts changed in 40 commits (14 bug fixes) and has 107 decision points**
  - commits: 40; bugfix_commits: 14; ai_commits: 28; authors: 7; top_author_share: 0.825; loc: 759; decision_points: 107; max_ccn: 43; commit_percentile: 0.9993; complexity_percentile: 0.999
  - [plugins/catalog-backend/src/service/DefaultEntitiesCatalog.ts:386](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/catalog-backend/src/service/DefaultEntitiesCatalog.ts#L386-L680): DefaultEntitiesCatalog.queryEntities: cyclomatic complexity 43
  - [plugins/catalog-backend/src/service/DefaultEntitiesCatalog.ts:236](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/catalog-backend/src/service/DefaultEntitiesCatalog.ts#L236-L331): DefaultEntitiesCatalog.runOrderedEntitiesQuery: cyclomatic complexity 13
  - [plugins/catalog-backend/src/service/DefaultEntitiesCatalog.ts:123](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/catalog-backend/src/service/DefaultEntitiesCatalog.ts#L123-L230): DefaultEntitiesCatalog.entities: cyclomatic complexity 12

### 7. tasks/NunjucksWorkflowRunner.ts changed in 37 commits (21 bug fixes) and has 133 decision points

Pain **36.99** (37 commits) · hotspot · 1 files · modules: typescript/plugins/scaffolder

> **Assessment** (claude-opus-5-5): NunjucksWorkflowRunner.ts is a top-percentile hotspot: 37 commits (21 bug fixes) and 133 decision points. Most of that complexity sits in executeStep (CCN 64, ~420 lines) and execute (CCN 20). executeStep handles the condition check, dry-run simulation, secret redaction, `each` iteration resolution and checkpointing all inline. Every scaffolder feature (recovery, permissions, status-check globals, secret redaction) has been added to these two methods, so bug fixes keep landing in the same place and fixing it now is warranted.
>
> **Suggested fix:** Extract the dry-run branch of executeStep (lines 490-537) and the secret/each-iteration context preparation (lines 539-587+) into dedicated classes, e.g. a DryRunStepExecutor and a StepContextBuilder. Also move the recovery/skip logic in execute (lines 943-1002) into a separate StepRecoveryPlanner that decides whether each step runs, is skipped, or is restored.

> - executeStep handles dry-run simulation inline, including secret redaction and example output generation. ([NunjucksWorkflowRunner.ts:490-531](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/scaffolder-backend/src/scaffolder/tasks/NunjucksWorkflowRunner.ts#L490-L531))
> - executeStep also validates and resolves the `each` iteration parameter within the same method. ([NunjucksWorkflowRunner.ts:563-581](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/scaffolder-backend/src/scaffolder/tasks/NunjucksWorkflowRunner.ts#L563-L581))
> - execute mixes permission authorization with the step loop setup. ([NunjucksWorkflowRunner.ts:932-938](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/scaffolder-backend/src/scaffolder/tasks/NunjucksWorkflowRunner.ts#L932-L938))
> - execute contains recovery state restoration and failure-based skip logic inside the main step loop. ([NunjucksWorkflowRunner.ts:960-1001](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/scaffolder-backend/src/scaffolder/tasks/NunjucksWorkflowRunner.ts#L960-L1001))

- **tasks/NunjucksWorkflowRunner.ts changed in 37 commits (21 bug fixes) and has 133 decision points**
  - commits: 37; bugfix_commits: 21; ai_commits: 11; authors: 16; top_author_share: 0.216; loc: 1106; decision_points: 133; max_ccn: 64; commit_percentile: 0.9989; complexity_percentile: 0.9997
  - [plugins/scaffolder-backend/src/scaffolder/tasks/NunjucksWorkflowRunner.ts:447](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/scaffolder-backend/src/scaffolder/tasks/NunjucksWorkflowRunner.ts#L447-L868): NunjucksWorkflowRunner.executeStep: cyclomatic complexity 64
  - [plugins/scaffolder-backend/src/scaffolder/tasks/NunjucksWorkflowRunner.ts:870](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/scaffolder-backend/src/scaffolder/tasks/NunjucksWorkflowRunner.ts#L870-L1072): NunjucksWorkflowRunner.execute: cyclomatic complexity 20
  - [plugins/scaffolder-backend/src/scaffolder/tasks/NunjucksWorkflowRunner.ts:181](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/scaffolder-backend/src/scaffolder/tasks/NunjucksWorkflowRunner.ts#L181-L209): collectSecretRedactions: cyclomatic complexity 10

### 8. service/OidcService.ts changed in 34 commits (12 bug fixes) and has 92 decision points

Pain **33.89** (34 commits) · hotspot · 1 files · modules: typescript/plugins/auth

> **Assessment** (claude-opus-5-5): OidcService.ts (698 LOC, 92 decision points, 34 commits with 12 bug fixes) packs the whole OIDC authorization server into one class and module. That includes redirect-URI pattern matching, static/CIMD client resolution, session handling, token exchange, refresh and revocation. exchangeCodeForToken (CCN 24) chains about 15 validation guards before persisting the code as used and issuing tokens. This churn and bug-fix rate in security-critical code justifies splitting it now.
>
> **Suggested fix:** Extract the authorization-code grant checks into a dedicated validator, e.g. `AuthorizationCodeGrantValidator.validate(params)`, that returns the verified session. This covers lines 616-686: code expiry/used, session lookup, client/redirect match, client auth, approval and PKCE. Separately, move createUrlPatternMatcher/validateRedirectUri/matchesRedirectUri into their own redirect-URI module.

> - exchangeCodeForToken interleaves many sequential validation guards for code state, session, client and PKCE. ([OidcService.ts:625-686](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/auth-backend/src/service/OidcService.ts#L625-L686))
> - The same method also persists state by marking the authorization code as used. ([OidcService.ts:694-697](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/auth-backend/src/service/OidcService.ts#L694-L697))
> - It also orchestrates token issuance, including optional refresh-token issuance with its own error handling. ([OidcService.ts:699-721](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/auth-backend/src/service/OidcService.ts#L699-L721))
> - Low-level URL pattern parsing and matching lives in the same module as the service. ([OidcService.ts:41-55](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/auth-backend/src/service/OidcService.ts#L41-L55))

- **service/OidcService.ts changed in 34 commits (12 bug fixes) and has 92 decision points**
  - commits: 34; bugfix_commits: 12; ai_commits: 1; authors: 11; top_author_share: 0.353; loc: 698; decision_points: 92; max_ccn: 24; commit_percentile: 0.9986; complexity_percentile: 0.9969
  - [plugins/auth-backend/src/service/OidcService.ts:599](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/auth-backend/src/service/OidcService.ts#L599-L731): OidcService.exchangeCodeForToken: cyclomatic complexity 24
  - [plugins/auth-backend/src/service/OidcService.ts:41](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/auth-backend/src/service/OidcService.ts#L41-L77): createUrlPatternMatcher: cyclomatic complexity 12
  - [plugins/auth-backend/src/service/OidcService.ts:143](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/auth-backend/src/service/OidcService.ts#L143-L185): readStaticClients: cyclomatic complexity 9

### 9. typescript/packages/core ⇄ typescript/plugins/app: mutual dependency, hidden coupling

Pain **7.08** (10 commits) · hidden_coupling · 3 files · modules: typescript/packages/core, typescript/plugins/app

> **Assessment** (claude-opus-5-5): packages/core-compat-api and plugins/app form a cycle: 24 references run app → core, and a single reference in convertLegacyAppOptions.tsx:34 points back into plugins/app. ForwardsCompatProvider.tsx (CompatIconsApi, CompatComponentsApi) and DefaultIconsApi.ts co-changed in 7 commits with no direct dependency, because each separately adapts between the legacy and new icon/component API shapes. Worth fixing now: the cycle can be cut by moving one reference, and the duplicated legacy-adaptation logic keeps forcing paired edits.
>
> **Suggested fix:** Move the legacy-adaptation helpers (e.g. DefaultIconsApi.withLegacySupport's lookup and whatever convertLegacyAppOptions imports from plugins/app) into packages/core-compat-api or a shared lower-level package, and have plugins/app import them from there. This removes the core → app reference and gives the icon adaptation a single home.

> - DefaultIconsApi in plugins/app contains its own legacy-compat wrapper that adds a getIcon component lookup to any IconsApi. ([DefaultIconsApi.ts:32-42](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/app/src/apis/DefaultIconsApi.ts#L32-L42))
> - The legacy wrapper builds icon components with createIconComponentLookup, the same adaptation concern the compat package handles. ([DefaultIconsApi.ts:41-41](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/app/src/apis/DefaultIconsApi.ts#L41))
> - ForwardsCompatProvider adapts the legacy AppContext components to the new SwappableComponentsApi, including converting plugins to legacy form. ([ForwardsCompatProvider.tsx:54-64](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/core-compat-api/src/compatWrapper/ForwardsCompatProvider.tsx#L54-L64))

- **compatWrapper/ForwardsCompatProvider.tsx and apis/DefaultIconsApi.ts changed together in 7 commits without a direct dependency**
  - cochanges: 7; confidence: 0.583; commits_a: 12; commits_b: 13; cross_stack: False
  - [packages/core-compat-api/src/compatWrapper/ForwardsCompatProvider.tsx:54](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/core-compat-api/src/compatWrapper/ForwardsCompatProvider.tsx#L54-L93): changed together 7×
  - [plugins/app/src/apis/DefaultIconsApi.ts:28](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/app/src/apis/DefaultIconsApi.ts#L28-L81): changed together 7×
- **typescript/packages/core and typescript/plugins/app depend on each other; removing the 1 reference(s) typescript/packages/core → typescript/plugins/app breaks the cycle**
  - refs_to_cut: 1; refs_other_direction: 24; cut: typescript/packages/core → typescript/plugins/app; suggestion: move or invert the 1 reference(s) from typescript/packages/core to typescript/plugins/app
  - [packages/core-compat-api/src/convertLegacyAppOptions.tsx:34](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/packages/core-compat-api/src/convertLegacyAppOptions.tsx#L34): depends on src/index.ts

### 10. typescript/plugins/search ⇄ typescript/plugins/user-settings: hidden coupling

Pain **4.17** (5 commits) · hidden_coupling · 2 files · modules: typescript/plugins/search, typescript/plugins/user-settings

> **Assessment** (claude-opus-5-5): plugins/search/src/alpha.tsx and plugins/user-settings/src/alpha.tsx changed together in 5 commits (confidence 0.833) without importing each other. Both files are new-frontend-system plugin entry points built from the same pattern of `factory`/`loader` extension definitions plus a `packageJson` info line, so the coupling most likely comes from sweeping migrations of the shared alpha frontend plugin API rather than from a real dependency between search and user-settings. The pain score is low (4.17), so this is a candidate for a cheap mitigation, not an urgent fix.
>
> **Suggested fix:** Move the repeated declaration boilerplate, such as the lazy `loader` page/component wiring and the `packageJson` info, into shared blueprint helpers in the frontend plugin API package so that API migrations change one place. Each alpha.tsx would then only supply its plugin-specific parameters.


- **src/alpha.tsx and src/alpha.tsx changed together in 5 commits without a direct dependency**
  - cochanges: 5; confidence: 0.833; commits_a: 12; commits_b: 6; cross_stack: False
  - [plugins/search/src/alpha.tsx:1](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/search/src/alpha.tsx#L1-L40): changed together 5×
  - [plugins/user-settings/src/alpha.tsx:1](https://github.com/backstage/backstage/blob/3e7b88dd5439be33672b146831f49c8d5a98b3da/plugins/user-settings/src/alpha.tsx#L1-L40): changed together 5×

## Modules

| module | purpose | files | LOC | commits | fan-in | fan-out | role |
|---|---|---:|---:|---:|---:|---:|---|
| typescript/plugins/catalog | Software catalog UI, backend processing, entity providers, graph view, and import. | 762 | 60,948 | 1198 | 17 | 19 |  |
| typescript/plugins/scaffolder | Software templates: wizard UI, task execution engine, and actions for GitHub, GitLab, Bitbucket. | 618 | 50,465 | 565 | 4 | 18 |  |
| typescript/packages/backend | Backend framework: plugin API, default services (database, cache, tasks), app wiring, OpenAPI utilities. | 277 | 21,685 | 461 | 22 | 11 |  |
| typescript/packages/core | Legacy frontend plugin API, app runtime, shared React components like sidebar and tables. | 375 | 21,368 | 254 | 24 | 8 |  |
| typescript/packages/cli | Command-line tool and modules for building, scaffolding, migrating, auth, and yarn patch checks. | 276 | 18,880 | 979 | 7 | 13 |  |
| typescript/packages/frontend | New frontend system: plugin API, app creation, sign-in, routing adapters, dynamic loading. | 185 | 13,571 | 940 | 21 | 9 |  |
| typescript/plugins/techdocs | Documentation site generation, cloud storage publishing, and reader UI with addons. | 193 | 13,491 | 244 | 5 | 15 |  |
| typescript/plugins/kubernetes | Shows Kubernetes workloads for entities; backend fan-out queries and cluster proxy. | 233 | 13,377 | 112 | 2 | 11 |  |
| typescript/packages/ui | Design system React components such as comboboxes and form controls. | 262 | 13,185 | 1063 | 13 | 1 |  |
| typescript/plugins/auth | Authentication backend, OIDC/OAuth flows, sign-in providers, and frontend auth helpers. | 215 | 10,801 | 165 | 6 | 9 |  |
| typescript/plugins/search | Search UI, indexing framework, and engines like Elasticsearch and Postgres. | 146 | 8,049 | 61 | 3 | 13 |  |
| typescript/plugins/notifications | User notifications: storage, broadcasts, UI, and email and Slack delivery. | 93 | 6,423 | 115 | 2 | 15 |  |
| typescript/packages/catalog | Entity model definitions, validation, and client for querying the software catalog. | 112 | 5,948 | 161 | 17 | 4 |  |
| typescript/packages/repo-tools | Monorepo maintenance tools: API reports, package metadata fixes, code generation. | 57 | 4,922 | 88 | 0 | 6 |  |
| typescript/packages/integration | SCM provider integration configs and credentials for GitHub, Azure, AWS, and others. | 86 | 4,906 | 117 | 13 | 6 |  |
| typescript/plugins/app | Core app plugin: frontend shell, backend static serving, navigation, visualizer, user settings. | 89 | 4,512 | 353 | 5 | 13 |  |
| typescript/plugins/events | Event bus service and modules ingesting events from Kafka, SQS, Pub/Sub, webhooks. | 112 | 4,377 | 69 | 5 | 6 |  |
| typescript/plugins/home | Customizable home page with card extensions and visit tracking. | 86 | 4,120 | 73 | 4 | 7 |  |
| typescript/packages/config | Reading configuration values and loading config files, sources, and schemas. | 35 | 2,998 | 39 | 23 | 3 |  |
| typescript/packages/techdocs-cli | CLI and embedded preview app for generating, serving, and publishing TechDocs. | 35 | 2,297 | 102 | 0 | 9 |  |
| typescript/packages/connections | Schema-defined external connection configs with auth methods, lookup, and backend service. | 43 | 2,256 | 384 | 2 | 4 |  |
| typescript/plugins/user-settings | User preferences UI and backend storage of per-user settings. | 52 | 2,185 | 28 | 2 | 9 |  |
| typescript/plugins/org | UI cards for users, groups, membership, and ownership. | 37 | 2,096 | 34 | 2 | 6 |  |
| typescript/plugins/permission | Authorization framework: policies, conditional rules, client, and backend evaluation. | 49 | 2,088 | 24 | 11 | 6 |  |
| typescript/plugins/devtools | Admin tools showing installed packages, config, and external dependency status. | 51 | 1,911 | 81 | 0 | 10 |  |
| typescript/packages/create-app | Scaffolds a new Backstage application from templates. | 24 | 1,644 | 47 | 0 | 22 |  |
| typescript/packages/eslint-plugin | Custom lint rules enforcing repository and package conventions. | 12 | 1,392 | 14 | 0 | 0 |  |
| typescript/packages/theme | Material UI theme definitions, palettes, page themes, and unified theme provider. | 21 | 1,087 | 8 | 5 | 0 |  |
| typescript/plugins/mcp-actions-backend | Exposes registered backend actions through a Model Context Protocol server. | 9 | 830 | 60 | 1 | 5 |  |
| typescript/plugins/signals | Real-time push messages from backend to frontend over persistent connections. | 25 | 800 | 24 | 4 | 8 |  |
| typescript/plugins/config-schema | UI for browsing the app's configuration schema. | 19 | 743 | 0 | 0 | 4 |  |
| typescript/plugins/bitbucket-cloud-common | Bitbucket Cloud API client with pagination and request options. | 8 | 701 | 7 | 2 | 1 |  |
| typescript/contrib | Community examples: read/write split catalog client and load-testing entity providers. | 6 | 624 | 3 | 0 | 5 |  |
| typescript/packages/app-defaults | Default options and components for creating a frontend app. | 8 | 527 | 5 | 3 | 4 |  |
| typescript/packages/dev-utils | Helpers for running a plugin in an isolated local development app. | 13 | 485 | 0 | 13 | 5 |  |
| typescript/plugins/mui-to-bui | Converts Material UI themes to the new UI library theme with preview. | 11 | 476 | 9 | 0 | 5 |  |
| typescript/(small modules) | Small shared utilities: opaque types, deferred promises, observables, durations, plus changesets and patches. | 28 | 459 | 2 | 28 | 3 |  |
| typescript/plugins/proxy | Backend HTTP proxy configured endpoints to external services. | 8 | 398 | 3 | 1 | 2 |  |
| typescript/packages/filter-predicates | Filter predicate expression types, parsing from config, and evaluation. | 8 | 378 | 25 | 7 | 3 |  |
| typescript/packages/yarn-plugin | Yarn plugin resolving backstage version references to npm versions. | 15 | 346 | 0 | 0 | 3 |  |
| typescript/packages/errors | Standard error classes and serialization for HTTP error responses. | 11 | 339 | 13 | 28 | 1 |  |
| typescript/(root files) | Top-level repository configuration and tooling scripts. | 3 | 314 | 6 | 0 | 0 |  |
| typescript/packages/module-federation-common | Shared dependency definitions for module federation hosts and remotes. | 5 | 156 | 9 | 2 | 1 |  |
| typescript/packages/release-manifests | Fetches release manifests listing package versions by version or release line. | 3 | 128 | 2 | 2 | 0 |  |
| typescript/packages/secrets-node-internal | Default secrets service resolving secret references through registered providers. | 6 | 118 | 6 | 0 | 3 |  |

## How this report was made

Everything above comes from deterministic analysis: tree-sitter parsing, import resolution, git history (renames followed, merges, bots and commits touching more than 50 files excluded) and graph algorithms. The LLM (claude-opus-5-5) only annotates the top issues and describes modules; it never changes the ranking. LLM answers: 11, cost $0.43, 34/38 cited claims verified verbatim against the source.
