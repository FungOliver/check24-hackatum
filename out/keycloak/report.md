# keycloak: code quality report

Commit [`94ec569eb1fb`](https://github.com/keycloak/keycloak/tree/94ec569eb1fb59aa79f5a2dbd5d55621c9436717) (2026-11-27). History window 2025-11-27 → 2026-11-27.

6221 files · 518,823 lines of code · 69 modules · 39,340 file dependencies · 3165 commits analysed (597 bug fixes, 182 AI-marked).

Issues are ranked by **pain**: the number of commits in the window that touched the code you would change to fix the issue, weighted by severity. Code nobody changes ranks low, however messy it is. The top list keeps a mix of problem types (at most 4 of one kind).

## Architecture at a glance

- **java**: 45 modules, 180 module dependencies; 0 modules sit in one dependency cycle; 0 module pairs depend on each other; foundation: java/common.
- **typescript**: 24 modules, 151 module dependencies; 19 modules sit in one dependency cycle; 41 module pairs depend on each other; foundation: typescript/apps/admin-ui/(files), typescript/apps/admin-ui/context, typescript/libs/keycloak-admin-client.

## Fix first (top 10)

### 1. issuance/OID4VCIssuerEndpoint.java changed in 71 commits (13 bug fixes) and has 218 decision points

Pain **70.95** (71 commits) · hotspot · 1 files · modules: java/services

> **Assessment** (claude-opus-5-5): OID4VCIssuerEndpoint is a 1451-LOC JAX-RS resource with 218 decision points that changed in 71 commits (13 bug fixes) by 18 authors. Its endpoint methods, especially requestCredential (CCN 45) and createCredentialOffer (CCN 22), inline request validation, encryption-parameter checks, authorization_details checks, offer-state storage, session-binding logic and event/error reporting. Because nearly every protocol change lands in these long methods, it is worth splitting now.
>
> **Suggested fix:** Extract the response-encryption checks (lines 821-855) and the credential_configuration_id/credential_identifier/authorization_details checks (lines 863-905) from requestCredential into a CredentialRequestValidator class. Each check should throw a typed exception that a single helper turns into the event error and the BadRequestException.

> - requestCredential validates response-encryption parameters inline, repeating log, event and exception code for each failing check. ([OID4VCIssuerEndpoint.java:841-846](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/services/src/main/java/org/keycloak/protocol/oid4vc/issuance/OID4VCIssuerEndpoint.java#L841-L846))
> - requestCredential also enforces authorization_details rules from the access token in the same method. ([OID4VCIssuerEndpoint.java:885-895](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/services/src/main/java/org/keycloak/protocol/oid4vc/issuance/OID4VCIssuerEndpoint.java#L885-L895))
> - createCredentialOffer contains session-binding decision logic based on token session type alongside HTTP parameter validation. ([OID4VCIssuerEndpoint.java:559-566](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/services/src/main/java/org/keycloak/protocol/oid4vc/issuance/OID4VCIssuerEndpoint.java#L559-L566))
> - createCredentialOffer persists offer state directly through the storage provider inside the REST method. ([OID4VCIssuerEndpoint.java:583-584](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/services/src/main/java/org/keycloak/protocol/oid4vc/issuance/OID4VCIssuerEndpoint.java#L583-L584))

- **issuance/OID4VCIssuerEndpoint.java changed in 71 commits (13 bug fixes) and has 218 decision points**
  - commits: 71; bugfix_commits: 13; ai_commits: 4; authors: 18; top_author_share: 0.282; loc: 1451; decision_points: 218; max_ccn: 45; commit_percentile: 0.9999; complexity_percentile: 0.9993
  - [services/src/main/java/org/keycloak/protocol/oid4vc/issuance/OID4VCIssuerEndpoint.java:781](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/services/src/main/java/org/keycloak/protocol/oid4vc/issuance/OID4VCIssuerEndpoint.java#L781-L1112): OID4VCIssuerEndpoint.requestCredential: cyclomatic complexity 45
  - [services/src/main/java/org/keycloak/protocol/oid4vc/issuance/OID4VCIssuerEndpoint.java:463](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/services/src/main/java/org/keycloak/protocol/oid4vc/issuance/OID4VCIssuerEndpoint.java#L463-L626): OID4VCIssuerEndpoint.createCredentialOffer: cyclomatic complexity 22
  - [services/src/main/java/org/keycloak/protocol/oid4vc/issuance/OID4VCIssuerEndpoint.java:1120](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/services/src/main/java/org/keycloak/protocol/oid4vc/issuance/OID4VCIssuerEndpoint.java#L1120-L1207): OID4VCIssuerEndpoint.validateRequestEncryption: cyclomatic complexity 20

### 2. oidc/TokenManager.java changed in 50 commits (8 bug fixes) and has 255 decision points

Pain **49.98** (50 commits) · hotspot · 1 files · modules: java/services

> **Assessment** (claude-opus-5-5): TokenManager.java (1428 LOC, 255 decision points, 50 commits with 8 bug fixes, 21 authors) is a hotspot. It handles token validation, refresh/confirmation binding verification, scope validation, user-info claim mapping, expiration computation, response building and logout token verification. Its most complex methods, isValidScope and generateUserInfoClaims (CCN 28 each), are unrelated concerns that end up in the same class, so every OIDC feature change (organizations, parameterized scopes, authorization details) lands here.
>
> **Suggested fix:** Extract isValidScope together with its helpers (getRequestedClientScopes, tryResolveOrganizationScope, tryResolveOrganizationClientScope, isRepeatableScope) into a dedicated ScopeValidator class. Move generateUserInfoClaims into a UserInfoClaimsMapper.

> - isValidScope has organization-specific rules for rejecting mixed organization scope types embedded inline. ([TokenManager.java:737-749](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/services/src/main/java/org/keycloak/protocol/oidc/TokenManager.java#L737-L749))
> - isValidScope branches on whether an authorization request context is present, so it carries two different scope-resolution strategies. ([TokenManager.java:762-795](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/services/src/main/java/org/keycloak/protocol/oidc/TokenManager.java#L762-L795))
> - Parameterized-scope repeatability checks, gated by a feature flag, were also added to the same method. ([TokenManager.java:814-847](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/services/src/main/java/org/keycloak/protocol/oidc/TokenManager.java#L814-L847))
> - generateUserInfoClaims is pure field-to-claim mapping made of repeated null checks, which is unrelated to token lifecycle logic. ([TokenManager.java:996-1010](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/services/src/main/java/org/keycloak/protocol/oidc/TokenManager.java#L996-L1010))

- **oidc/TokenManager.java changed in 50 commits (8 bug fixes) and has 255 decision points**
  - commits: 50; bugfix_commits: 8; ai_commits: 2; authors: 21; top_author_share: 0.16; loc: 1428; decision_points: 255; max_ccn: 28; commit_percentile: 0.9996; complexity_percentile: 0.9996
  - [services/src/main/java/org/keycloak/protocol/oidc/TokenManager.java:730](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/services/src/main/java/org/keycloak/protocol/oidc/TokenManager.java#L730-L851): TokenManager.isValidScope: cyclomatic complexity 28
  - [services/src/main/java/org/keycloak/protocol/oidc/TokenManager.java:996](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/services/src/main/java/org/keycloak/protocol/oidc/TokenManager.java#L996-L1085): TokenManager.generateUserInfoClaims: cyclomatic complexity 28
  - [services/src/main/java/org/keycloak/protocol/oidc/TokenManager.java:180](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/services/src/main/java/org/keycloak/protocol/oidc/TokenManager.java#L180-L290): TokenManager.validateToken: cyclomatic complexity 26

### 3. typescript/apps/admin-ui/(files) ⇄ typescript/apps/admin-ui/components: mutual dependency, foundation depends on feature

Pain **33.0** (33 commits) · tangle · 23 files · modules: typescript/apps/admin-ui/(files), typescript/apps/admin-ui/components

> **Assessment** (claude-opus-5-5): The shared `components` folder and the admin-ui root files depend on each other: 24 references go from components to root files and 57 go the other way. The components side reaches up mostly for `useAdminClient` in `src/admin-client.tsx` and helpers in `src/util.ts`. The root (`PageHeader.tsx`, `index.ts`) imports and re-exports many components. With 33 commits in the window this tangle is active and worth untangling while the cut is still small.
>
> **Suggested fix:** Move `useAdminClient`/admin-client setup and the formatter helpers (`emptyFormatter`, `upperCaseFormatter`) out of the root files into a lower-level module (e.g. `src/admin-client/` or `src/utils/`) that components import. This leaves root files like `index.ts` and `PageHeader.tsx` as the only consumers of components.

> - GroupComponent imports the admin client hook from the root admin-client file. ([GroupComponent.tsx:16-16](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/components/dynamic/GroupComponent.tsx#L16))
> - RoleMapping depends on root-level formatting utilities as well as the admin client. ([RoleMapping.tsx:16-17](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/components/role-mapping/RoleMapping.tsx#L16-L17))
> - ClientSelect, a reusable form control, fetches data via the root admin client. ([ClientSelect.tsx:14-14](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/components/client/ClientSelect.tsx#L14))
> - The root PageHeader imports a component from the components folder, which closes the cycle. ([PageHeader.tsx:11-11](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/PageHeader.tsx#L11))

- **typescript/apps/admin-ui/components and typescript/apps/admin-ui/(files) depend on each other; removing the 24 reference(s) typescript/apps/admin-ui/components → typescript/apps/admin-ui/(files) breaks the cycle**
  - refs_to_cut: 24; refs_other_direction: 57; cut: typescript/apps/admin-ui/components → typescript/apps/admin-ui/(files); suggestion: move or invert the 24 reference(s) from typescript/apps/admin-ui/components to typescript/apps/admin-ui/(files)
  - [js/apps/admin-ui/src/components/dynamic/GroupComponent.tsx:16](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/components/dynamic/GroupComponent.tsx#L16): depends on src/admin-client.tsx
  - [js/apps/admin-ui/src/components/group/GroupPickerDialog.tsx:31](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/components/group/GroupPickerDialog.tsx#L31): depends on src/admin-client.tsx
  - [js/apps/admin-ui/src/components/users/UserSelect.tsx:26](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/components/users/UserSelect.tsx#L26): depends on src/admin-client.tsx
- **Foundation module typescript/apps/admin-ui/(files) depends on feature module typescript/apps/admin-ui/components (57 refs)**
  - refs: 57; foundation: typescript/apps/admin-ui/(files)
  - [js/apps/admin-ui/src/PageHeader.tsx:11](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/PageHeader.tsx#L11): foundation code depends on help-enabler/HelpHeader.tsx
  - [js/apps/admin-ui/src/index.ts:59](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/index.ts#L59): foundation code depends on copy-to-clipboard-button/CopyToClipboardButton.tsx
  - [js/apps/admin-ui/src/index.ts:71](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/index.ts#L71): foundation code depends on bread-crumb/GroupBreadCrumbs.tsx

### 4. deployment/KeycloakProcessor.java changed in 31 commits (9 bug fixes) and has 145 decision points

Pain **30.89** (31 commits) · hotspot · 1 files · modules: java/quarkus/deployment

> **Assessment** (claude-opus-5-5): KeycloakProcessor is a 1046-line Quarkus build processor with 145 decision points, changed in 31 commits (9 bug fixes) by 15 authors. It bundles unrelated build steps (management interface, datasource/XA checks, user-defined JPA persistence units, RESTEasy, FIPS, provider factory loading, script providers), and the densest churn-prone logic is the persistence.xml-to-AdditionalPersistenceUnitBuildItem translation (CCN 24 and 17). It is worth splitting now because each feature area's fixes keep landing in the same file.
>
> **Suggested fix:** Move produceUserDefinedPersistenceUnits, enlistMappingFileEntities, resolveUserDefinedDialect, isResourceLocal, getDatasourceNameFromPersistenceXml and related helpers into a dedicated UserPersistenceUnitProcessor, with a plain helper class that converts a PersistenceUnitDescriptor into an AdditionalPersistenceUnitBuildItem (validation, property filtering, mapping-file entity enlistment as separate methods).

> - produceUserDefinedPersistenceUnits mixes validation of reserved names and transaction type with building the persistence unit item. ([KeycloakProcessor.java:535-542](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/quarkus/deployment/src/main/java/org/keycloak/quarkus/deployment/KeycloakProcessor.java#L535-L542))
> - The same method also maps and filters persistence.xml properties into builder properties. ([KeycloakProcessor.java:564-576](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/quarkus/deployment/src/main/java/org/keycloak/quarkus/deployment/KeycloakProcessor.java#L564-L576))
> - enlistMappingFileEntities parses orm.xml and repeats near-identical loops for entities, mapped superclasses and embeddables. ([KeycloakProcessor.java:615-632](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/quarkus/deployment/src/main/java/org/keycloak/quarkus/deployment/KeycloakProcessor.java#L615-L632))
> - Implicit orm.xml handling uses a 'no-file' sentinel in two places, adding branching that is easy to get wrong. ([KeycloakProcessor.java:592-598](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/quarkus/deployment/src/main/java/org/keycloak/quarkus/deployment/KeycloakProcessor.java#L592-L598))

- **deployment/KeycloakProcessor.java changed in 31 commits (9 bug fixes) and has 145 decision points**
  - commits: 31; bugfix_commits: 9; ai_commits: 2; authors: 15; top_author_share: 0.226; loc: 1046; decision_points: 145; max_ccn: 24; commit_percentile: 0.9993; complexity_percentile: 0.9964
  - [quarkus/deployment/src/main/java/org/keycloak/quarkus/deployment/KeycloakProcessor.java:516](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/quarkus/deployment/src/main/java/org/keycloak/quarkus/deployment/KeycloakProcessor.java#L516-L587): KeycloakProcessor.produceUserDefinedPersistenceUnits: cyclomatic complexity 24
  - [quarkus/deployment/src/main/java/org/keycloak/quarkus/deployment/KeycloakProcessor.java:589](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/quarkus/deployment/src/main/java/org/keycloak/quarkus/deployment/KeycloakProcessor.java#L589-L639): KeycloakProcessor.enlistMappingFileEntities: cyclomatic complexity 17
  - [quarkus/deployment/src/main/java/org/keycloak/quarkus/deployment/KeycloakProcessor.java:1126](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/quarkus/deployment/src/main/java/org/keycloak/quarkus/deployment/KeycloakProcessor.java#L1126-L1160): KeycloakProcessor.loadDeployedScriptProviders: cyclomatic complexity 10

### 5. utils/RepresentationToModel.java changed in 29 commits (2 bug fixes) and has 375 decision points

Pain **28.99** (29 commits) · hotspot · 1 files · modules: java/server-spi

> **Assessment** (claude-opus-5-5): RepresentationToModel is a 1592-line static utility with 375 decision points, changed in 29 commits by 15 authors. It converts every representation type (clients, components, roles, groups, authorization policies/resources/scopes, organizations) into models. It also performs persistence calls, validation and feature-specific logic inline. Because every domain area funnels through this one class, it is a merge-conflict and regression magnet, and the high churn justifies splitting it soon.
>
> **Suggested fix:** Split the class per domain. Move the client methods (createClient, updateClient, updateClientProperties) into a ClientRepresentationImporter, and move the authorization methods (importPolicies, updateScopes, updateResources, updateAssociatedPolicies) into a separate AuthorizationRepresentationImporter. Leave RepresentationToModel as thin delegating facades.

> - createClient persists a new client via the realm rather than only mapping fields. ([RepresentationToModel.java:370-370](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/server-spi-private/src/main/java/org/keycloak/models/utils/RepresentationToModel.java#L370))
> - createClient embeds feature-flag and provider lookup logic for client types. ([RepresentationToModel.java:372-375](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/server-spi-private/src/main/java/org/keycloak/models/utils/RepresentationToModel.java#L372-L375))
> - createClient validates authentication flow overrides and throws on unresolved references, mixing validation into mapping. ([RepresentationToModel.java:403-405](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/server-spi-private/src/main/java/org/keycloak/models/utils/RepresentationToModel.java#L403-L405))
> - updateComponent queries provider configuration from the session to filter and sanitize config values during mapping. ([RepresentationToModel.java:1235-1243](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/server-spi-private/src/main/java/org/keycloak/models/utils/RepresentationToModel.java#L1235-L1243))

- **utils/RepresentationToModel.java changed in 29 commits (2 bug fixes) and has 375 decision points**
  - commits: 29; bugfix_commits: 2; ai_commits: 0; authors: 15; top_author_share: 0.207; loc: 1592; decision_points: 375; max_ccn: 22; commit_percentile: 0.999; complexity_percentile: 0.9998
  - [server-spi-private/src/main/java/org/keycloak/models/utils/RepresentationToModel.java:367](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/server-spi-private/src/main/java/org/keycloak/models/utils/RepresentationToModel.java#L367-L444): RepresentationToModel.createClient: cyclomatic complexity 22
  - [server-spi-private/src/main/java/org/keycloak/models/utils/RepresentationToModel.java:1213](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/server-spi-private/src/main/java/org/keycloak/models/utils/RepresentationToModel.java#L1213-L1264): RepresentationToModel.updateComponent: cyclomatic complexity 20
  - [server-spi-private/src/main/java/org/keycloak/models/utils/RepresentationToModel.java:455](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/server-spi-private/src/main/java/org/keycloak/models/utils/RepresentationToModel.java#L455-L533): RepresentationToModel.updateClient: cyclomatic complexity 19

### 6. typescript/apps/admin-ui/(files) ⇄ typescript/apps/admin-ui/groups: mutual dependency, foundation depends on feature

Pain **23.0** (23 commits) · tangle · 12 files · modules: typescript/apps/admin-ui/(files), typescript/apps/admin-ui/groups

> **Assessment** (claude-opus-5-5): The admin-ui root files and `groups` form a cycle: `groups` components (GroupsSection, Members, GroupTree, MembersModal) import root-level `admin-client`, `help-urls` and `util` (12 refs). Meanwhile the root barrel `src/index.ts` re-exports about 15 `groups` components as the package's public API. Because the barrel sits in the same root module as the shared client and helpers, foundation code appears to depend on a feature, and 23 commits in the window touch this tangle.
>
> **Suggested fix:** Move the shared infrastructure files (`admin-client.tsx`, `util.ts`, `help-urls.ts`) into a dedicated foundation folder such as `src/shared/` and update the `groups` imports. That leaves the root `index.ts` as a pure entry-point barrel that only depends downward.

> - The root barrel re-exports group feature components, creating the foundation→feature dependency. ([index.ts:158-165](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/index.ts#L158-L165))
> - Members imports both the root admin client and a formatting helper from the root util module. ([Members.tsx:26-31](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/groups/Members.tsx#L26-L31))
> - Even nested group components reach back up to the root admin client. ([GroupTree.tsx:25-25](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/groups/components/GroupTree.tsx#L25))

- **typescript/apps/admin-ui/groups and typescript/apps/admin-ui/(files) depend on each other; removing the 12 reference(s) typescript/apps/admin-ui/groups → typescript/apps/admin-ui/(files) breaks the cycle**
  - refs_to_cut: 12; refs_other_direction: 15; cut: typescript/apps/admin-ui/groups → typescript/apps/admin-ui/(files); suggestion: move or invert the 12 reference(s) from typescript/apps/admin-ui/groups to typescript/apps/admin-ui/(files)
  - [js/apps/admin-ui/src/groups/GroupsSection.tsx:23](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/groups/GroupsSection.tsx#L23): depends on src/admin-client.tsx
  - [js/apps/admin-ui/src/groups/GroupsSection.tsx:30](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/groups/GroupsSection.tsx#L30): depends on src/help-urls.ts
  - [js/apps/admin-ui/src/groups/Members.tsx:26](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/groups/Members.tsx#L26): depends on src/admin-client.tsx
- **Foundation module typescript/apps/admin-ui/(files) depends on feature module typescript/apps/admin-ui/groups (15 refs)**
  - refs: 15; foundation: typescript/apps/admin-ui/(files)
  - [js/apps/admin-ui/src/index.ts:158](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/index.ts#L158): foundation code depends on components/CheckableTreeView.tsx
  - [js/apps/admin-ui/src/index.ts:159](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/index.ts#L159): foundation code depends on components/DeleteGroup.tsx
  - [js/apps/admin-ui/src/index.ts:160](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/index.ts#L160): foundation code depends on components/GroupToolbar.tsx

### 7. java/model/infinispan ⇄ java/model/jpa: 2× hidden coupling

Pain **13.31** (15 commits) · hidden_coupling · 3 files · modules: java/model/infinispan, java/model/jpa

> **Assessment** (claude-opus-5-5): InfinispanOrganizationProvider (cache layer) and JpaOrganizationProvider (store) both implement OrganizationProvider independently and changed together in 15 commits (confidence 0.79), and the cache changed in all 7 commits touching OrganizationEntity. Every new organization query or attribute must be mirrored by hand in the caching decorator, which keeps the delegate as a plain field. This is the expected cost of the decorator pattern, but the lockstep edits show there is no shared mechanism enforcing what must be cached or invalidated.
>
> **Suggested fix:** Extract the per-method cache logic (key building with suffixes like ORG_COUNT_KEY_SUFFIX/ORG_MEMBERS_COUNT_KEY_SUFFIX and invalidation) into a shared abstract caching base or helper that unmodified OrganizationProvider methods pass through by default. Then a new JPA query only needs an explicit cache override when it is actually cached.

> - The Infinispan provider implements the same interface as the JPA provider and wraps a delegate rather than depending on the JPA class. ([InfinispanOrganizationProvider.java:48-57](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/model/infinispan/src/main/java/org/keycloak/models/cache/infinispan/organization/InfinispanOrganizationProvider.java#L48-L57))
> - The cache layer hand-maintains its own cache key schemes for organization counts and membership counts. ([InfinispanOrganizationProvider.java:50-52](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/model/infinispan/src/main/java/org/keycloak/models/cache/infinispan/organization/InfinispanOrganizationProvider.java#L50-L52))
> - JpaOrganizationProvider is a parallel implementation of OrganizationProvider backed directly by the EntityManager. ([JpaOrganizationProvider.java:87-97](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/model/jpa/src/main/java/org/keycloak/organization/jpa/JpaOrganizationProvider.java#L87-L97))
> - OrganizationEntity's named queries (e.g. lookups by alias, domain, count) correspond to lookups the cache provider separately caches, such as getByAlias and getByDomainName. ([OrganizationEntity.java:42-46](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/model/jpa/src/main/java/org/keycloak/models/jpa/entities/OrganizationEntity.java#L42-L46))

- **organization/InfinispanOrganizationProvider.java and jpa/JpaOrganizationProvider.java changed together in 15 commits without a direct dependency**
  - cochanges: 15; confidence: 0.789; commits_a: 19; commits_b: 22; cross_stack: False
  - [model/infinispan/src/main/java/org/keycloak/models/cache/infinispan/organization/InfinispanOrganizationProvider.java:48](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/model/infinispan/src/main/java/org/keycloak/models/cache/infinispan/organization/InfinispanOrganizationProvider.java#L48-L682): changed together 15×
  - [model/jpa/src/main/java/org/keycloak/organization/jpa/JpaOrganizationProvider.java:87](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/model/jpa/src/main/java/org/keycloak/organization/jpa/JpaOrganizationProvider.java#L87-L1175): changed together 15×
- **organization/InfinispanOrganizationProvider.java and entities/OrganizationEntity.java changed together in 7 commits without a direct dependency**
  - cochanges: 7; confidence: 1.0; commits_a: 19; commits_b: 7; cross_stack: False
  - [model/infinispan/src/main/java/org/keycloak/models/cache/infinispan/organization/InfinispanOrganizationProvider.java:48](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/model/infinispan/src/main/java/org/keycloak/models/cache/infinispan/organization/InfinispanOrganizationProvider.java#L48-L682): changed together 7×
  - [model/jpa/src/main/java/org/keycloak/models/jpa/entities/OrganizationEntity.java:39](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/model/jpa/src/main/java/org/keycloak/models/jpa/entities/OrganizationEntity.java#L39-L219): changed together 7×

### 8. typescript/apps/admin-ui/(files) ⇄ typescript/apps/admin-ui/utils: mutual dependency, foundation depends on feature

Pain **12.0** (12 commits) · tangle · 6 files · modules: typescript/apps/admin-ui/(files), typescript/apps/admin-ui/utils

> **Assessment** (claude-opus-5-5): The admin-ui `utils` folder and the root `src` files form a cycle: root components (PageNav, PageHeader, util.ts) use 5 utils helpers, while 3 utils modules import back into root (`admin-client.tsx`, `environment-types.ts`). The back-edges come from data-fetching hooks (useCurrentUser, useSortedResourceTypes) and a URL helper that are not generic utilities. With 12 commits in the window, this is a modest but cheap cleanup.
>
> **Suggested fix:** Move useCurrentUser.ts and useSortedResourceTypes.ts out of `utils` into the feature or root area that owns `admin-client` (e.g. next to admin-client.tsx or a `hooks/` folder). Have client-url.ts take the base URL as a parameter or move the `Environment` type down into utils, so `utils` no longer imports from the root.

> - useCurrentUser in utils depends on the root admin client and on whoami context, so it is an app-level data hook rather than a generic utility. ([useCurrentUser.ts:4-5](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/utils/useCurrentUser.ts#L4-L5))
> - useSortedResourceTypes fetches via the root admin client, which creates another utils→root edge. ([useSortedResourceTypes.ts:3-4](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/utils/useSortedResourceTypes.ts#L3-L4))
> - client-url.ts imports the root Environment type, a third back-reference. ([client-url.ts:2-2](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/utils/client-url.ts#L2))
> - Root PageHeader relies on several utils helpers, which is the legitimate downward direction. ([PageHeader.tsx:17-19](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/PageHeader.tsx#L17-L19))

- **Foundation module typescript/apps/admin-ui/(files) depends on feature module typescript/apps/admin-ui/utils (5 refs)**
  - refs: 5; foundation: typescript/apps/admin-ui/(files)
  - [js/apps/admin-ui/src/PageNav.tsx:20](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/PageNav.tsx#L20): foundation code depends on utils/useIsFeatureEnabled.ts
  - [js/apps/admin-ui/src/PageHeader.tsx:17](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/PageHeader.tsx#L17): foundation code depends on utils/joinPath.ts
  - [js/apps/admin-ui/src/PageHeader.tsx:18](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/PageHeader.tsx#L18): foundation code depends on utils/useIsFeatureEnabled.ts
- **typescript/apps/admin-ui/utils and typescript/apps/admin-ui/(files) depend on each other; removing the 3 reference(s) typescript/apps/admin-ui/utils → typescript/apps/admin-ui/(files) breaks the cycle**
  - refs_to_cut: 3; refs_other_direction: 5; cut: typescript/apps/admin-ui/utils → typescript/apps/admin-ui/(files); suggestion: move or invert the 3 reference(s) from typescript/apps/admin-ui/utils to typescript/apps/admin-ui/(files)
  - [js/apps/admin-ui/src/utils/useCurrentUser.ts:4](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/utils/useCurrentUser.ts#L4): depends on src/admin-client.tsx
  - [js/apps/admin-ui/src/utils/client-url.ts:2](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/utils/client-url.ts#L2): depends on src/environment-types.ts
  - [js/apps/admin-ui/src/utils/useSortedResourceTypes.ts:3](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/utils/useSortedResourceTypes.ts#L3): depends on src/admin-client.tsx

### 9. typescript/apps/admin-ui/(files) ⇄ typescript/apps/admin-ui/page: mutual dependency, foundation depends on feature

Pain **12.0** (12 commits) · tangle · 7 files · modules: typescript/apps/admin-ui/(files), typescript/apps/admin-ui/page

> **Assessment** (claude-opus-5-5): The root `src/` files of admin-ui hold two kinds of code. One is app composition: `routes.tsx` aggregates feature routes, `index.ts` re-exports the page components and `PageNav.tsx` builds navigation. The other is shared infrastructure that features import: `admin-client.tsx` and the route types in `routes.tsx`. As a result, `page/` and the root depend on each other, with 5 references one way and 4 the other. The cycle is cheap to break because only 4 imports from `page/` point back to the root, and the area changed 12 times in the window.
>
> **Suggested fix:** Move `admin-client.tsx` into a shared module such as `src/shared/admin-client.tsx`. Extract `AppRouteObject`/`AppRouteObjectHandle` and the related route types from `src/routes.tsx` into a standalone `src/route-types.ts`, then point `page/*.tsx` at these new locations.

> - The root routes file aggregates feature routes, including the page feature's routes, which makes it a composition layer. ([routes.tsx:14-14](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/routes.tsx#L14))
> - The same root routes file also defines shared route types that feature modules need, which mixes contracts with composition. ([routes.tsx:24-26](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/routes.tsx#L24-L26))
> - Page feature components reach back into the root for the admin client hook. ([PageHandler.tsx:13-13](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/page/PageHandler.tsx#L13))
> - The root index re-exports page feature components, so the root depends on page. ([index.ts:205-207](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/index.ts#L205-L207))

- **Foundation module typescript/apps/admin-ui/(files) depends on feature module typescript/apps/admin-ui/page (5 refs)**
  - refs: 5; foundation: typescript/apps/admin-ui/(files)
  - [js/apps/admin-ui/src/PageNav.tsx:16](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/PageNav.tsx#L16): foundation code depends on page/routes.tsx
  - [js/apps/admin-ui/src/index.ts:205](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/index.ts#L205): foundation code depends on page/Page.tsx
  - [js/apps/admin-ui/src/index.ts:206](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/index.ts#L206): foundation code depends on page/PageHandler.tsx
- **typescript/apps/admin-ui/page and typescript/apps/admin-ui/(files) depend on each other; removing the 4 reference(s) typescript/apps/admin-ui/page → typescript/apps/admin-ui/(files) breaks the cycle**
  - refs_to_cut: 4; refs_other_direction: 5; cut: typescript/apps/admin-ui/page → typescript/apps/admin-ui/(files); suggestion: move or invert the 4 reference(s) from typescript/apps/admin-ui/page to typescript/apps/admin-ui/(files)
  - [js/apps/admin-ui/src/page/PageList.tsx:19](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/page/PageList.tsx#L19): depends on src/admin-client.tsx
  - [js/apps/admin-ui/src/page/Page.tsx:8](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/page/Page.tsx#L8): depends on src/admin-client.tsx
  - [js/apps/admin-ui/src/page/PageHandler.tsx:13](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/js/apps/admin-ui/src/page/PageHandler.tsx#L13): depends on src/admin-client.tsx

### 10. java/scim/core ⇄ java/scim/model: 5× hidden coupling

Pain **11.01** (16 commits) · hidden_coupling · 7 files · modules: java/scim/core, java/scim/model

> **Assessment** (claude-opus-5-5): The core SPI types `ScimResourceTypeProvider`, `ModelSchema` and `AbstractModelSchema` co-change 6–9 times with their concrete `scim/model` implementations (`UserResourceTypeProvider`, `GroupResourceTypeProvider`, `UserCoreModelSchema`, `GroupCoreModelSchema`). These implementations reach the core types only indirectly, through `AbstractScimResourceTypeProvider` and `AbstractUserModelSchema`, so the coupling is not visible as a direct dependency. The SPI contract is still being widened alongside the implementations rather than staying stable, so each new feature forces edits on both sides of the module boundary.
>
> **Suggested fix:** Extract membership-change tracking into a dedicated collaborator in scim/core, such as a `MembershipChangeTracker` that providers receive. This removes the `membershipChanges` state from `UserCoreModelSchema`/`GroupCoreModelSchema` and keeps `pollMembershipChanges` off the core `ScimResourceTypeProvider`/`ModelSchema` contracts, so new features stop requiring paired core and model edits.

> - UserResourceTypeProvider reaches the core SPI only indirectly via AbstractScimResourceTypeProvider, explaining why no direct dependency is detected. ([UserResourceTypeProvider.java:58-58](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/scim/model/src/main/java/org/keycloak/scim/model/user/UserResourceTypeProvider.java#L58))
> - The provider overrides a membership-change polling method, a feature-specific operation threaded through the provider contract. ([UserResourceTypeProvider.java:71-72](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/scim/model/src/main/java/org/keycloak/scim/model/user/UserResourceTypeProvider.java#L71-L72))
> - GroupCoreModelSchema holds mutable membership-change state inside what should be a schema/mapping class. ([GroupCoreModelSchema.java:36-36](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/scim/model/src/main/java/org/keycloak/scim/model/group/GroupCoreModelSchema.java#L36))
> - UserCoreModelSchema duplicates the same membership-change state, indicating a cross-cutting concern replicated in each implementation. ([UserCoreModelSchema.java:37-37](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/scim/model/src/main/java/org/keycloak/scim/model/user/UserCoreModelSchema.java#L37))

- **spi/ScimResourceTypeProvider.java and user/UserResourceTypeProvider.java changed together in 9 commits without a direct dependency**
  - cochanges: 9; confidence: 0.6; commits_a: 15; commits_b: 33; cross_stack: False
  - [scim/core/src/main/java/org/keycloak/scim/resource/spi/ScimResourceTypeProvider.java:25](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/scim/core/src/main/java/org/keycloak/scim/resource/spi/ScimResourceTypeProvider.java#L25-L173): changed together 9×
  - [scim/model/src/main/java/org/keycloak/scim/model/user/UserResourceTypeProvider.java:58](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/scim/model/src/main/java/org/keycloak/scim/model/user/UserResourceTypeProvider.java#L58-L359): changed together 9×
- **schema/ModelSchema.java and group/GroupCoreModelSchema.java changed together in 6 commits without a direct dependency**
  - cochanges: 6; confidence: 0.857; commits_a: 7; commits_b: 19; cross_stack: False
  - [scim/core/src/main/java/org/keycloak/scim/resource/schema/ModelSchema.java:22](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/scim/core/src/main/java/org/keycloak/scim/resource/schema/ModelSchema.java#L22-L168): changed together 6×
  - [scim/model/src/main/java/org/keycloak/scim/model/group/GroupCoreModelSchema.java:33](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/scim/model/src/main/java/org/keycloak/scim/model/group/GroupCoreModelSchema.java#L33-L277): changed together 6×
- **schema/ModelSchema.java and user/UserCoreModelSchema.java changed together in 6 commits without a direct dependency**
  - cochanges: 6; confidence: 0.857; commits_a: 7; commits_b: 19; cross_stack: False
  - [scim/core/src/main/java/org/keycloak/scim/resource/schema/ModelSchema.java:22](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/scim/core/src/main/java/org/keycloak/scim/resource/schema/ModelSchema.java#L22-L168): changed together 6×
  - [scim/model/src/main/java/org/keycloak/scim/model/user/UserCoreModelSchema.java:35](https://github.com/keycloak/keycloak/blob/94ec569eb1fb59aa79f5a2dbd5d55621c9436717/scim/model/src/main/java/org/keycloak/scim/model/user/UserCoreModelSchema.java#L35-L315): changed together 6×
- … and 2 more findings

## Modules

| module | purpose | files | LOC | commits | fan-in | fan-out | role |
|---|---|---:|---:|---:|---:|---:|---|
| java/services | Main server logic: OIDC/SAML protocols, authentication flows, brokering, admin REST, keys. | 1628 | 155,287 | 2826 | 15 | 7 |  |
| java/server-spi | Server extension interfaces, model APIs and model/representation conversion utilities. | 879 | 41,925 | 612 | 26 | 2 |  |
| java/model/jpa | JPA database persistence for realms, users, clients, authorization, organizations, events, sessions. | 326 | 34,615 | 496 | 7 | 7 |  |
| java/model/infinispan | Infinispan caching of realms/users, session storage, clustering and JGroups configuration. | 390 | 33,977 | 443 | 2 | 8 |  |
| java/core | Shared representations, JOSE/JWT tokens, token verification, SD-JWT and mdoc credential handling. | 355 | 24,044 | 150 | 33 | 1 |  |
| java/saml-core | SAML protocol library: XML parsing, writing, signatures, encryption, bindings, assertions. | 402 | 21,479 | 38 | 4 | 1 |  |
| typescript/apps/admin-ui/clients | Client management: settings, authorization, keys, scopes, advanced options, and SSF stream configuration. | 128 | 19,042 | 106 | 10 | 11 |  |
| typescript/apps/admin-ui/realm | Realm creation, realm settings tabs (tokens, policies, translations), and realm roles. | 106 | 15,043 | 94 | 5 | 10 |  |
| java/quarkus/runtime | Quarkus server runtime: CLI, config property mapping, JPA setup, HTTP client, tracing. | 146 | 13,620 | 282 | 1 | 8 |  |
| java/federation/ldap | LDAP/Active Directory user storage provider with attribute, group and role mappers. | 92 | 10,496 | 82 | 1 | 8 |  |
| java/integration/client-cli | Command-line tools for admin operations and client registration. | 94 | 9,282 | 71 | 0 | 2 |  |
| java/model/storage-private | Storage managers combining local and federated data, migrations, export/import, persistent sessions. | 119 | 9,162 | 108 | 11 | 4 |  |
| java/ssf/transmitter | Shared Signals transmitter: stream management, subject handling, security event token delivery. | 82 | 8,660 | 113 | 1 | 8 |  |
| typescript/apps/admin-ui/user | User details (credentials, groups, IdP links, organizations) and LDAP/Kerberos user federation setup. | 68 | 8,453 | 53 | 8 | 12 |  |
| typescript/apps/admin-ui/components | Reusable admin widgets: group/user pickers, role mapping, dynamic forms, key-value and time inputs. | 71 | 7,703 | 65 | 15 | 10 |  |
| java/common | Low-level shared utilities: Base64, URI building, reflection, feature profile, crypto helpers, constants. | 76 | 7,306 | 85 | 39 | 0 | foundation |
| typescript/apps/admin-ui/identity-providers | Identity provider setup, advanced settings, mappers, credential sets, and display ordering. | 62 | 6,191 | 72 | 4 | 8 |  |
| typescript/libs/keycloak-admin-client | Typed REST client for the admin API: resource classes, representation definitions, query types. | 112 | 5,823 | 92 | 21 | 0 | foundation |
| typescript/apps/admin-ui/authentication | Authentication flow editor with diagrams, draggable steps, and OTP/WebAuthn policy settings. | 41 | 4,887 | 20 | 3 | 6 |  |
| typescript/libs/ui-shared | Shared UI library: data tables, form controls, user profile fields, masthead, alerts, selects. | 61 | 4,693 | 41 | 0 | 1 |  |
| typescript/apps/account-ui | End-user account console: linked accounts, security credentials, shared resources, applications, verifiable credentials. | 44 | 4,573 | 55 | 0 | 1 |  |
| java/operator | Kubernetes operator: controllers and dependent resources deploying and updating server instances. | 49 | 4,218 | 81 | 0 | 5 |  |
| java/integration/admin-client-core | Java admin REST client: typed resources for realms, users, clients, groups, plus token management. | 85 | 4,129 | 58 | 3 | 2 |  |
| java/adapters/saml/core | Core SAML service-provider adapter: deployment config parsing, browser SSO and ECP authentication handlers. | 50 | 4,040 | 10 | 2 | 4 |  |
| java/rest/admin-v2/services | Implementation of version 2 admin client API with validation and OpenAPI generation. | 39 | 3,589 | 122 | 0 | 8 |  |
| java/scim/core | SCIM protocol core: schemas, attributes, filtering, search and patch requests. | 42 | 3,230 | 133 | 4 | 3 |  |
| java/authz/policy | Built-in authorization policy types: role, group, client, user, time, JavaScript, aggregate, UMA. | 28 | 3,108 | 31 | 1 | 3 |  |
| typescript/apps/admin-ui/permissions-configuration | Fine-grained admin permissions: resource types, assigned policies, and permission evaluation. | 24 | 2,883 | 12 | 2 | 7 |  |
| typescript/apps/admin-ui/client-scopes | Client scope list, creation form, and protocol mapper management screens. | 15 | 2,637 | 37 | 3 | 7 |  |
| typescript/apps/admin-ui/organizations | Organization management: domains, members, invitations, linked identity providers. | 19 | 2,507 | 33 | 5 | 9 |  |
| java/rest/admin-ui-ext | Extra REST endpoints serving the admin console: role mappings, sessions, brute-force users. | 33 | 2,492 | 29 | 0 | 5 |  |
| typescript/apps/admin-ui/groups | Group tree navigation, group tables, members, and group role mappings. | 17 | 2,373 | 39 | 5 | 7 |  |
| java/ssf/core | Shared Signals Framework types: CAEP events, subjects, streams, transmitter metadata. | 66 | 2,299 | 29 | 2 | 4 |  |
| java/scim/model | Maps SCIM user and group resources to internal models with JPA filter queries. | 20 | 2,235 | 187 | 1 | 7 |  |
| java/quarkus/config-api | Declarations of server configuration options: database, HTTP, logging, caching, tracing. | 32 | 2,132 | 65 | 6 | 1 |  |
| java/misc | Build tooling: vulnerability-to-issue reporting, DB compatibility checks, theme message verification. | 40 | 2,036 | 41 | 0 | 0 |  |
| java/authz/client | Java client for authorization services: permissions, protected resources, policies, token requests. | 24 | 1,934 | 2 | 0 | 2 |  |
| java/model/storage | Base classes and SPIs for pluggable user and group storage providers. | 39 | 1,925 | 13 | 11 | 3 |  |
| java/adapters/saml/wildfly | WildFly subsystem extension that configures and deploys the SAML adapter for applications. | 28 | 1,883 | 0 | 0 | 2 |  |
| java/crypto/fips1402 | FIPS 140-2 compliant crypto provider using BouncyCastle FIPS libraries. | 11 | 1,747 | 4 | 0 | 3 |  |
| java/crypto/default | Default BouncyCastle crypto provider: certificates, OCSP, ECDH, PEM, Argon2 password hashing. | 14 | 1,659 | 8 | 0 | 3 |  |
| java/adapters/saml/wildfly-elytron | Plugs SAML adapter into WildFly Elytron security, with Infinispan-backed session tracking. | 14 | 1,455 | 0 | 1 | 5 |  |
| java/model/storage-services | Directory and single-file export/import providers plus user storage admin endpoints. | 22 | 1,366 | 8 | 0 | 7 |  |
| java/ssf/services | Realm and admin REST endpoints bootstrapping Shared Signals Framework support. | 6 | 1,305 | 6 | 0 | 7 |  |
| typescript/apps/admin-ui/events | Search and display of user events and admin events. | 6 | 1,265 | 1 | 8 | 12 |  |
| typescript/apps/admin-ui/(files) | Admin console shell: app routes, left navigation, admin client setup, banners, cache clearing. | 17 | 1,229 | 26 | 18 | 19 | foundation |
| java/quarkus/deployment | Quarkus build-time processors preparing the server, Liquibase and persistence at augmentation. | 13 | 1,192 | 32 | 0 | 9 |  |
| java/federation/ipatuura | User storage federation via Ipatuura SCIM service, with matching authenticator. | 8 | 1,180 | 2 | 0 | 6 |  |
| java/crypto/elytron | Crypto provider implementation built on WildFly Elytron instead of BouncyCastle. | 10 | 1,029 | 4 | 0 | 3 |  |
| java/federation/kerberos | Kerberos user federation and SPNEGO/password authentication against Kerberos. | 9 | 1,014 | 11 | 1 | 5 |  |
| java/federation/sssd | User federation through SSSD over D-Bus, with PAM authentication via native libraries. | 21 | 945 | 0 | 0 | 4 |  |
| java/rest/admin-v2/api | Interfaces and representations for version 2 admin API, mainly OIDC/SAML clients. | 23 | 920 | 86 | 2 | 1 |  |
| java/util | Test utilities: embedded LDAP server and Kerberos keytab creation. | 5 | 701 | 6 | 0 | 1 |  |
| typescript/apps/admin-ui/sessions | Session listing with filters and revocation dialog. | 5 | 586 | 1 | 3 | 7 |  |
| java/scim/client | Java client for SCIM endpoints: users, groups, schemas, configuration. | 11 | 520 | 21 | 0 | 3 |  |
| java/scim/services | Realm-scoped REST endpoints exposing SCIM resource types. | 4 | 513 | 37 | 0 | 5 |  |
| java/authzen | AuthZEN authorization API endpoint per realm plus well-known discovery metadata. | 7 | 490 | 15 | 0 | 4 |  |
| java/(small modules) | Leftover small pieces: SAML principal, JAAS login module, RESTEasy client providers, distribution dependency copying. | 8 | 485 | 6 | 3 | 4 |  |
| typescript/apps/admin-ui/dashboard | Realm dashboard page showing server info and enabled features. | 4 | 482 | 3 | 2 | 5 |  |
| java/integration/admin-client-jackson3 | Jackson 3 serialization support variants for the admin REST client. | 13 | 470 | 1 | 0 | 3 |  |
| typescript/apps/admin-ui/context | React contexts for current realm, user identity, access rights, server info, groups, identity providers. | 10 | 435 | 9 | 18 | 3 | foundation |
| typescript/apps/admin-ui/workflows | Workflow list and detail pages with routing. | 5 | 410 | 4 | 1 | 5 |  |
| typescript/apps/admin-ui/page | Generic list and detail pages driven by extension page handlers. | 5 | 394 | 4 | 2 | 5 |  |
| java/integration/client-registration | Java client for the dynamic client registration REST API. | 7 | 370 | 3 | 0 | 2 |  |
| typescript/apps/admin-ui/utils | Small helpers: feature flags, permission checks, path params, string replacement, type utilities. | 17 | 334 | 13 | 17 | 3 |  |
| java/adapters/spi/adapter-spi | Shared adapter interfaces: HTTP facade, session stores, session ID mapping, authentication outcomes. | 11 | 209 | 0 | 3 | 0 |  |
| typescript/apps/create-keycloak-theme | Command-line script that scaffolds a new custom theme project. | 1 | 134 | 0 | 0 | 0 |  |
| typescript/themes-vendor | Single build script bundling third-party vendor assets for themes. | 1 | 42 | 2 | 0 | 0 |  |
| typescript/apps/admin-ui/root | Single small entry file for the admin UI application. | 1 | 31 | 0 | 1 | 3 |  |

## How this report was made

Everything above comes from deterministic analysis: tree-sitter parsing, import resolution, git history (renames followed, merges, bots and commits touching more than 50 files excluded) and graph algorithms. The LLM (claude-opus-5-5) only annotates the top issues and describes modules; it never changes the ranking. LLM answers: 12, cost $0.56, 39/40 cited claims verified verbatim against the source.
