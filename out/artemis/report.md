# artemis: code quality report

Commit [`d8fc4519563d`](https://github.com/ls1intum/Artemis/tree/d8fc4519563de28366e80edd77d2020a2c7a5157) (2026-11-27). History window 2025-11-27 → 2026-11-27.

6653 files · 538,021 lines of code · 70 modules · 36,833 file dependencies · 1898 commits analysed (463 bug fixes, 85 AI-marked).

Issues are ranked by **pain**: the number of commits in the window that touched the code you would change to fix the issue, weighted by severity. Code nobody changes ranks low, however messy it is. The top list keeps a mix of problem types (at most 4 of one kind).

## Architecture at a glance

- **java**: 35 modules, 412 module dependencies; 33 modules sit in one dependency cycle; 152 module pairs depend on each other; foundation: java/core.
- **typescript**: 35 modules, 360 module dependencies; 33 modules sit in one dependency cycle; 116 module pairs depend on each other; foundation: typescript/core, typescript/foundation.

## Fix first (top 10)

### 1. java/localvc ⇄ java/programming: mutual dependency, module boundary violation, layering violation

Pain **102.6** (109 commits) · tangle · 59 files · modules: java/localvc, java/programming

> **Assessment** (claude-opus-5-5): java/programming and java/localvc form a cycle: programming makes 68 references into localvc (GitService, LocalVCRepositoryUri, LocalVCPushProcessingService, etc.) and localvc makes 137 references back, 63 of them into programming internals (repository ×29, service ×16, exception ×11, web ×7). Even the JPA entity ProgrammingExercise imports localvc's service-layer LocalVCRepositoryUri and a localvc exception. With 109 commits in the window, this tangle is under heavy change and worth addressing.
>
> **Suggested fix:** Move LocalVCRepositoryUri (and LocalVCInternalException) out of localvc.service into a shared domain/dto package that both modules can use. Then route LocalVCServletService's lookups of tokens, exercises and participations through a programming api facade instead of the internal repository and service classes.

> - The JPA entity ProgrammingExercise depends on a localvc service class and exception, which inverts the layering. ([ProgrammingExercise.java:54-55](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/programming/domain/ProgrammingExercise.java#L54-L55))
> - RepositoryService in programming imports several localvc Git services, including GitService and BareGitRepositoryService. ([RepositoryService.java:55-60](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/programming/service/RepositoryService.java#L55-L60))
> - LocalVCServletService uses programming's internal repositories and services directly rather than an api package. ([LocalVCServletService.java:60-66](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/localvc/service/LocalVCServletService.java#L60-L66))
> - LocalVCServletService is a PROFILE_LOCALVC bean, yet PROFILE_CORE programming classes depend on localvc. ([LocalVCServletService.java:78-80](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/localvc/service/LocalVCServletService.java#L78-L80))

- **java/programming and java/localvc depend on each other; removing the 68 reference(s) java/programming → java/localvc breaks the cycle**
  - refs_to_cut: 68; refs_other_direction: 137; cut: java/programming → java/localvc; suggestion: move or invert the 68 reference(s) from java/programming to java/localvc
  - [src/main/java/de/tum/cit/aet/artemis/programming/web/ProgrammingExerciseParticipationResource.java:67](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/programming/web/ProgrammingExerciseParticipationResource.java#L67): depends on service/LocalVCRepositoryUri.java
  - [src/main/java/de/tum/cit/aet/artemis/programming/service/RepositoryService.java:55](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/programming/service/RepositoryService.java#L55): depends on service/BareGitRepositoryService.java
  - [src/main/java/de/tum/cit/aet/artemis/programming/service/RepositoryService.java:56](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/programming/service/RepositoryService.java#L56): depends on service/GitService.java
- **java/localvc reaches into java/programming internals (63 refs outside api/spi/dto/dtos/domain/model/models)**
  - refs: 63; target_enforced: False; rule: java/programming exposes an api package; only api, spi, dto, dtos, domain, model, models should be used from outside; by_package: repository ×29, service ×16, exception ×11, web ×7
  - [src/main/java/de/tum/cit/aet/artemis/localvc/service/LocalVCServletService.java:60](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/localvc/service/LocalVCServletService.java#L60): uses internal repository/ParticipationVCSAccessTokenRepository.java
  - [src/main/java/de/tum/cit/aet/artemis/localvc/service/LocalVCServletService.java:61](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/localvc/service/LocalVCServletService.java#L61): uses internal repository/ProgrammingExerciseBuildConfigRepository.java
  - [src/main/java/de/tum/cit/aet/artemis/localvc/service/LocalVCServletService.java:62](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/localvc/service/LocalVCServletService.java#L62): uses internal repository/ProgrammingExerciseRepository.java
- **Layering inverted in java/programming → java/localvc: 17 refs from lower to higher layers**
  - refs: 17; layer_order: presentation → application → persistence → domain
  - [src/main/java/de/tum/cit/aet/artemis/programming/web/repository/RepositoryProgrammingExerciseParticipationResource.java:52](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/programming/web/repository/RepositoryProgrammingExerciseParticipationResource.java#L52): lower layer depends on service/GitService.java
  - [src/main/java/de/tum/cit/aet/artemis/programming/web/repository/RepositoryProgrammingExerciseParticipationResource.java:53](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/programming/web/repository/RepositoryProgrammingExerciseParticipationResource.java#L53): lower layer depends on service/LocalVCPushProcessingService.java
  - [src/main/java/de/tum/cit/aet/artemis/programming/web/repository/RepositoryProgrammingExerciseParticipationResource.java:54](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/programming/web/repository/RepositoryProgrammingExerciseParticipationResource.java#L54): lower layer depends on service/LocalVCRepositoryUri.java

### 2. java/exercise ⇄ java/programming: mutual dependency, module boundary violation, layering violation

Pain **97.4** (103 commits) · tangle · 52 files · modules: java/exercise, java/programming

> **Assessment** (claude-opus-5-5): The generic exercise module (ParticipationService) directly imports programming internals: repositories, services, exceptions. This makes 133 references back into java/programming, which itself has 212 references into java/exercise, forming a cycle across a pair of modules touched by 103 commits. The boundary violation (37 refs into repository/service/exception) and the ProgrammingExercise entity depending on ExerciseDateService make this worth fixing, since every change to either module risks rippling through the other.
>
> **Suggested fix:** Define an SPI interface in java/exercise (e.g. ExerciseTypeParticipationHandler) that ParticipationService calls. Implement it in java/programming so the programming repositories, UriService, and CI/VCS exception handling move there, and the 133 exercise→programming refs are inverted.

> - ParticipationService in the exercise module imports programming-internal repositories rather than an api package. ([ParticipationService.java:79-82](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/exercise/service/ParticipationService.java#L79-L82))
> - ParticipationService also depends on programming-specific CI/VCS exceptions and services, showing it orchestrates programming integration. ([ParticipationService.java:77-83](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/exercise/service/ParticipationService.java#L77-L83))
> - The ProgrammingExercise JPA entity imports an application-layer service from the exercise module, inverting the layering. ([ProgrammingExercise.java:53-53](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/programming/domain/ProgrammingExercise.java#L53))
> - A programming web resource depends on the exercise module's authorization check service. ([RepositoryProgrammingExerciseParticipationResource.java:51-51](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/programming/web/repository/RepositoryProgrammingExerciseParticipationResource.java#L51))

- **java/exercise and java/programming depend on each other; removing the 133 reference(s) java/exercise → java/programming breaks the cycle**
  - refs_to_cut: 133; refs_other_direction: 212; cut: java/exercise → java/programming; suggestion: move or invert the 133 reference(s) from java/exercise to java/programming
  - [src/main/java/de/tum/cit/aet/artemis/exercise/service/ParticipationService.java:71](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/exercise/service/ParticipationService.java#L71): depends on domain/OnlineIdeExperienceLevel.java
  - [src/main/java/de/tum/cit/aet/artemis/exercise/service/ParticipationService.java:72](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/exercise/service/ParticipationService.java#L72): depends on domain/ProgrammingExercise.java
  - [src/main/java/de/tum/cit/aet/artemis/exercise/service/ParticipationService.java:73](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/exercise/service/ParticipationService.java#L73): depends on domain/ProgrammingExerciseStudentParticipation.java
- **java/exercise reaches into java/programming internals (37 refs outside api/spi/dto/dtos/domain/model/models)**
  - refs: 37; target_enforced: False; rule: java/programming exposes an api package; only api, spi, dto, dtos, domain, model, models should be used from outside; by_package: repository ×18, service ×15, exception ×4
  - [src/main/java/de/tum/cit/aet/artemis/exercise/service/ParticipationService.java:77](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/exercise/service/ParticipationService.java#L77): uses internal exception/ContinuousIntegrationException.java
  - [src/main/java/de/tum/cit/aet/artemis/exercise/service/ParticipationService.java:78](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/exercise/service/ParticipationService.java#L78): uses internal exception/VersionControlException.java
  - [src/main/java/de/tum/cit/aet/artemis/exercise/service/ParticipationService.java:79](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/exercise/service/ParticipationService.java#L79): uses internal repository/ProgrammingExerciseBuildConfigRepository.java
- **Layering inverted in java/programming → java/exercise: 2 refs from lower to higher layers**
  - refs: 2; layer_order: presentation → application → persistence → domain
  - [src/main/java/de/tum/cit/aet/artemis/programming/web/repository/RepositoryProgrammingExerciseParticipationResource.java:51](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/programming/web/repository/RepositoryProgrammingExerciseParticipationResource.java#L51): lower layer depends on service/ParticipationAuthorizationCheckService.java
  - [src/main/java/de/tum/cit/aet/artemis/programming/domain/ProgrammingExercise.java:53](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/programming/domain/ProgrammingExercise.java#L53): lower layer depends on service/ExerciseDateService.java

### 3. java/assessment ⇄ java/exercise: mutual dependency, module boundary violation, layering violation

Pain **94.8** (96 commits) · tangle · 42 files · modules: java/assessment, java/exercise

> **Assessment** (claude-opus-5-5): java/exercise and java/assessment form a cycle with 128 references from exercise to assessment and 164 in the other direction, touched by 96 commits in the window. Exercise services such as SubmissionService and ParticipationService import assessment's internal repositories and services directly (35 boundary refs), even though assessment exposes an api package. The Result entity in assessment's domain layer also imports exercise's ExerciseDateService, which inverts the layering.
>
> **Suggested fix:** Route SubmissionService's and ParticipationService's use of ResultRepository, FeedbackRepository, ComplaintRepository and FeedbackService through a facade in assessment's api package. Also remove the ExerciseDateService call from Result by passing the needed date or moving that pure date computation into the exercise domain.

> - SubmissionService imports several assessment-internal repositories and a service instead of an api facade. ([SubmissionService.java:37-42](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/exercise/service/SubmissionService.java#L37-L42))
> - ParticipationService depends on the assessment Result domain and its internal ResultRepository. ([ParticipationService.java:36-38](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/exercise/service/ParticipationService.java#L36-L38))
> - The Result JPA entity in assessment's domain layer depends on an exercise application-layer service. ([Result.java:53-53](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/assessment/domain/Result.java#L53))
> - StudentParticipationRepository depends on assessment DTOs for feedback queries, which ties exercise persistence to assessment types. ([StudentParticipationRepository.java:37-38](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/exercise/repository/StudentParticipationRepository.java#L37-L38))

- **java/exercise and java/assessment depend on each other; removing the 128 reference(s) java/exercise → java/assessment breaks the cycle**
  - refs_to_cut: 128; refs_other_direction: 164; cut: java/exercise → java/assessment; suggestion: move or invert the 128 reference(s) from java/exercise to java/assessment
  - [src/main/java/de/tum/cit/aet/artemis/exercise/repository/StudentParticipationRepository.java:36](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/exercise/repository/StudentParticipationRepository.java#L36): depends on domain/AssessmentType.java
  - [src/main/java/de/tum/cit/aet/artemis/exercise/repository/StudentParticipationRepository.java:37](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/exercise/repository/StudentParticipationRepository.java#L37): depends on dto/FeedbackAffectedStudentDTO.java
  - [src/main/java/de/tum/cit/aet/artemis/exercise/repository/StudentParticipationRepository.java:38](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/exercise/repository/StudentParticipationRepository.java#L38): depends on dto/FeedbackDetailDTO.java
- **java/exercise reaches into java/assessment internals (35 refs outside api/spi/dto/dtos/domain/model/models)**
  - refs: 35; target_enforced: False; rule: java/assessment exposes an api package; only api, spi, dto, dtos, domain, model, models should be used from outside; by_package: repository ×25, service ×10
  - [src/main/java/de/tum/cit/aet/artemis/exercise/service/ParticipationService.java:38](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/exercise/service/ParticipationService.java#L38): uses internal repository/ResultRepository.java
  - [src/main/java/de/tum/cit/aet/artemis/exercise/service/SubmissionService.java:37](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/exercise/service/SubmissionService.java#L37): uses internal repository/ComplaintRepository.java
  - [src/main/java/de/tum/cit/aet/artemis/exercise/service/SubmissionService.java:38](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/exercise/service/SubmissionService.java#L38): uses internal repository/FeedbackRepository.java
- **Layering inverted in java/assessment → java/exercise: 1 refs from lower to higher layers**
  - refs: 1; layer_order: presentation → application → persistence → domain
  - [src/main/java/de/tum/cit/aet/artemis/assessment/domain/Result.java:53](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/assessment/domain/Result.java#L53): lower layer depends on service/ExerciseDateService.java

### 4. typescript/exercise ⇄ typescript/programming: mutual dependency

Pain **90.0** (90 commits) · tangle · 38 files · modules: typescript/exercise, typescript/programming

> **Assessment** (claude-opus-5-5): The generic `app/exercise` module and `app/programming` import each other: 74 references go from exercise to programming and 205 go the other way, with 90 commits in the window. Shared exercise UI such as ExerciseHeaderComponent, ResultComponent and ResultHistoryDropdownComponent, along with ExerciseService, pulls in programming-specific entities, utils, services and components. Any change to programming can therefore ripple into the generic exercise layer that every exercise type depends on.
>
> **Suggested fix:** Move programming-agnostic helpers such as `isProgrammingExerciseStudentParticipation`/`isResultPreliminary` and the `ProgrammingExercise`/`ProgrammingSubmission` model types into `app/exercise/shared` (next to the existing participation models). Replace direct embedding of `ProgrammingBuildNotificationsComponent` and `ExternalCloningService` with content projection or an injection token that programming provides.

> - The generic ExerciseHeaderComponent directly imports a programming-specific UI component. ([exercise-header.component.ts:17-17](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/exercise/exercise-headers/exercise-header/exercise-header.component.ts#L17))
> - ResultComponent depends on programming utilities for preliminary-result and participation-type checks. ([result.component.ts:33-33](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/exercise/result/result.component.ts#L33))
> - ExerciseService imports concrete subtype models from both programming and modeling, so it maps every exercise type itself. ([exercise.service.ts:16-18](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/exercise/services/exercise.service.ts#L16-L18))
> - The exercise header actions use a programming service for repository cloning. ([exercise-header-actions.component.ts:20-20](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/exercise/exercise-headers/exercise-header-actions/exercise-header-actions.component.ts#L20))

- **typescript/exercise and typescript/programming depend on each other; removing the 74 reference(s) typescript/exercise → typescript/programming breaks the cycle**
  - refs_to_cut: 74; refs_other_direction: 205; cut: typescript/exercise → typescript/programming; suggestion: move or invert the 74 reference(s) from typescript/exercise to typescript/programming
  - [src/main/webapp/app/exercise/exercise-headers/exercise-header-actions/exercise-header-actions.component.ts:20](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/exercise/exercise-headers/exercise-header-actions/exercise-header-actions.component.ts#L20): depends on services/external-cloning.service.ts
  - [src/main/webapp/app/exercise/exercise-headers/exercise-header/exercise-header.component.ts:17](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/exercise/exercise-headers/exercise-header/exercise-header.component.ts#L17): depends on build-notifications/programming-build-notifications.component.ts
  - [src/main/webapp/app/exercise/exercise-headers/exercise-headers-information/result-history-dropdown/result-history-dropdown.component.ts:40](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/exercise/exercise-headers/exercise-headers-information/result-history-dropdown/result-history-dropdown.component.ts#L40): depends on entities/programming-submission.model.ts

### 5. base-chatbot/iris-base-chatbot.component.ts changed in 29 commits (3 bug fixes) and has 187 decision points

Pain **28.95** (29 commits) · hotspot · 1 files · modules: typescript/iris

> **Assessment** (claude-opus-5-5): IrisBaseChatbotComponent is a 1216-LOC Angular component with 187 decision points that changed in 29 commits by 9 authors, including 3 bug fixes. Its constructor alone (complexity 53) wires media-query listeners, LLM-consent flow, route params, and several effects that manage scroll anchoring, streamed-draft finalization and message animations. That concentration makes every chat UX change touch the same fragile constructor, so it is worth splitting now.
>
> **Suggested fix:** Extract the scroll/anchor and live-draft finalization logic (the rawMessages effect, pendingAnchorScroll, exchangeAnchorActive, liveAssistantDraftRunId state and scroll helpers) into a dedicated injectable IrisChatScrollController service that the component calls. Also move the session-reset effect into that service.

> - The constructor mixes browser media-query listener setup with consent handling and route-param subscriptions. ([iris-base-chatbot.component.ts:531-557](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/iris/overview/base-chatbot/iris-base-chatbot.component.ts#L531-L557))
> - A single message effect branches over draft finalization, intermediate messages, anchor scroll, non-streamed answers and initial loads, coupling scroll behavior to streaming state. ([iris-base-chatbot.component.ts:584-625](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/iris/overview/base-chatbot/iris-base-chatbot.component.ts#L584-L625))
> - Session changes reset many unrelated mutable fields by hand, showing scattered UI state owned by the component. ([iris-base-chatbot.component.ts:564-572](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/iris/overview/base-chatbot/iris-base-chatbot.component.ts#L564-L572))
> - handleKey combines ghost-text acceptance, sending, and direct DOM textarea manipulation. ([iris-base-chatbot.component.ts:1276-1302](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/iris/overview/base-chatbot/iris-base-chatbot.component.ts#L1276-L1302))

- **base-chatbot/iris-base-chatbot.component.ts changed in 29 commits (3 bug fixes) and has 187 decision points**
  - commits: 29; bugfix_commits: 3; ai_commits: 1; authors: 9; top_author_share: 0.345; loc: 1216; decision_points: 187; max_ccn: 53; commit_percentile: 0.9998; complexity_percentile: 0.9984
  - [src/main/webapp/app/iris/overview/base-chatbot/iris-base-chatbot.component.ts:523](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/iris/overview/base-chatbot/iris-base-chatbot.component.ts#L523-L795): IrisBaseChatbotComponent.constructor: cyclomatic complexity 53
  - [src/main/webapp/app/iris/overview/base-chatbot/iris-base-chatbot.component.ts:1275](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/iris/overview/base-chatbot/iris-base-chatbot.component.ts#L1275-L1308): IrisBaseChatbotComponent.handleKey: cyclomatic complexity 13
  - [src/main/webapp/app/iris/overview/base-chatbot/iris-base-chatbot.component.ts:1477](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/iris/overview/base-chatbot/iris-base-chatbot.component.ts#L1477-L1503): IrisBaseChatbotComponent.filterSessionsBetween: cyclomatic complexity 12

### 6. update/programming-exercise-update.component.ts changed in 25 commits (3 bug fixes) and has 271 decision points

Pain **25.0** (25 commits) · hotspot · 1 files · modules: typescript/programming

> **Assessment** (claude-opus-5-5): ProgrammingExerciseUpdateComponent is a 1438-LOC Angular component with 271 decision points, changed in 25 commits by 14 authors (3 bug fixes). It mixes route-mode detection and data loading (ngOnInit, CCN 27), per-language form validation (validateExercisePackageName, CCN 17), persistence (persistExercise, CCN 15) and profile/feature configuration in one class, so every new language, import source or validation rule lands here. That churn and complexity make it worth splitting now.
>
> **Suggested fix:** Extract the validate* methods (package name, title, short name, bonus points, submission limit) into a pure ProgrammingExerciseValidationService that takes the exercise and mode and returns ValidationReason[]. Use a per-language regex map in place of the switch in validateExercisePackageName.

> - ngOnInit derives five mode flags from URL segments, then branches on them to pick the import, exam or course loading paths. ([programming-exercise-update.component.ts:624-641](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/programming/manage/update/programming-exercise-update.component.ts#L624-L641))
> - ngOnInit also reads environment and feature configuration from the profile service alongside its data-loading logic. ([programming-exercise-update.component.ts:692-697](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/programming/manage/update/programming-exercise-update.component.ts#L692-L697))
> - Package-name validation hardcodes a per-language switch of regexes inside the component, so adding a language requires editing it. ([programming-exercise-update.component.ts:1547-1566](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/programming/manage/update/programming-exercise-update.component.ts#L1547-L1566))
> - Validation depends on the same scattered mode flags, so its correctness is coupled to the route-parsing state. ([programming-exercise-update.component.ts:1543-1543](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/programming/manage/update/programming-exercise-update.component.ts#L1543))

- **update/programming-exercise-update.component.ts changed in 25 commits (3 bug fixes) and has 271 decision points**
  - commits: 25; bugfix_commits: 3; ai_commits: 0; authors: 14; top_author_share: 0.44; loc: 1438; decision_points: 271; max_ccn: 27; commit_percentile: 0.9996; complexity_percentile: 0.9999
  - [src/main/webapp/app/programming/manage/update/programming-exercise-update.component.ts:603](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/programming/manage/update/programming-exercise-update.component.ts#L603-L699): ProgrammingExerciseUpdateComponent.ngOnInit: cyclomatic complexity 27
  - [src/main/webapp/app/programming/manage/update/programming-exercise-update.component.ts:1541](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/programming/manage/update/programming-exercise-update.component.ts#L1541-L1598): ProgrammingExerciseUpdateComponent.validateExercisePackageName: cyclomatic complexity 17
  - [src/main/webapp/app/programming/manage/update/programming-exercise-update.component.ts:946](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/programming/manage/update/programming-exercise-update.component.ts#L946-L1001): ProgrammingExerciseUpdateComponent.persistExercise: cyclomatic complexity 15

### 7. service/LocalVCServletService.java changed in 22 commits (2 bug fixes) and has 80 decision points

Pain **21.6** (22 commits) · hotspot · 1 files · modules: java/localvc

> **Assessment** (claude-opus-5-5): LocalVCServletService is a top hotspot (22 commits, 80 decision points, 526 LOC) because authenticateAndAuthorizeGitRequest (CCN 14) and authenticateUser (CCN 12) pack every Git-over-HTTP concern into one flow. That flow covers build-agent shortcuts, rate-limit spending and refunds, credential matching for five mechanisms, account-state checks, authorization, access logging and email notices. Each new credential type or rate-limit rule edits the same two methods, which explains the churn and makes regressions likely on the hottest exam path.
>
> **Suggested fix:** Extract credential checking into a GitCredentialAuthenticator, with one strategy per mechanism: agent token, user VCS token, participation token, repository token and password. Its single authenticate method should also own the spend/refund rate-limit logic, so authenticateAndAuthorizeGitRequest only orchestrates authenticate, authorize and log.

> - Rate-limit spending and refunding is interleaved with credential checks in several branches of authenticateUser. ([LocalVCServletService.java:357-393](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/localvc/service/LocalVCServletService.java#L357-L393))
> - authenticateUser tries multiple credential mechanisms sequentially, each returning a different AuthenticationMechanism. ([LocalVCServletService.java:367-380](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/localvc/service/LocalVCServletService.java#L367-L380))
> - The top-level method also handles build-agent shortcuts before normal authentication. ([LocalVCServletService.java:191-200](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/localvc/service/LocalVCServletService.java#L191-L200))
> - Access logging and email notification side effects are mixed into the authorization flow. ([LocalVCServletService.java:257-268](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/localvc/service/LocalVCServletService.java#L257-L268))

- **service/LocalVCServletService.java changed in 22 commits (2 bug fixes) and has 80 decision points**
  - commits: 22; bugfix_commits: 2; ai_commits: 0; authors: 4; top_author_share: 0.864; loc: 526; decision_points: 80; max_ccn: 14; commit_percentile: 0.9994; complexity_percentile: 0.9818
  - [src/main/java/de/tum/cit/aet/artemis/localvc/service/LocalVCServletService.java:175](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/localvc/service/LocalVCServletService.java#L175-L272): LocalVCServletService.authenticateAndAuthorizeGitRequest: cyclomatic complexity 14
  - [src/main/java/de/tum/cit/aet/artemis/localvc/service/LocalVCServletService.java:314](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/localvc/service/LocalVCServletService.java#L314-L396): LocalVCServletService.authenticateUser: cyclomatic complexity 12
  - [src/main/java/de/tum/cit/aet/artemis/localvc/service/LocalVCServletService.java:802](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/localvc/service/LocalVCServletService.java#L802-L838): LocalVCServletService.checkAccessToStaffRepository: cyclomatic complexity 11

### 8. services/iris-chat.service.ts changed in 21 commits (2 bug fixes) and has 180 decision points

Pain **20.96** (21 commits) · hotspot · 1 files · modules: typescript/iris

> **Assessment** (claude-opus-5-5): IrisChatService (1038 LOC, 180 decision points, 21 commits by 8 authors) combines the chat session lifecycle, websocket run/partial-message reconciliation, unread-badge counting and lecture 'point-out' version verification with navigation and alerts in a single service. Its most complex spots, next (CCN 15), handleMessageWebsocketPayload (13) and handleWebsocketMessage (12), sit in unrelated feature areas. Any change to one of these features means editing the same high-churn file, so splitting it is worth doing now.
>
> **Suggested fix:** Extract the point-out verification and navigation logic (the versions subscriber at L1299-1326, navigateToPointOutUnchecked, acknowledgeRejectedPointOut, applyVerifiedPointOut) into a dedicated IrisPointOutService that IrisChatService delegates to.

> - The websocket payload handler mixes run-tracking bookkeeping, unread-badge counting and message-list state updates in one method. ([iris-chat.service.ts:786-796](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/iris/overview/services/iris-chat.service.ts#L786-L796))
> - The same handler also manages context switching and live-draft UI state, which affects scroll behavior. ([iris-chat.service.ts:805-814](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/iris/overview/services/iris-chat.service.ts#L805-L814))
> - The CCN-15 subscriber performs material-version verification of point-outs and selects user-facing alerts, which is unrelated to chat messaging. ([iris-chat.service.ts:1307-1323](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/iris/overview/services/iris-chat.service.ts#L1307-L1323))
> - Point-out handling also checks navigation currency through a separate material version service. ([iris-chat.service.ts:1300-1300](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/iris/overview/services/iris-chat.service.ts#L1300))

- **services/iris-chat.service.ts changed in 21 commits (2 bug fixes) and has 180 decision points**
  - commits: 21; bugfix_commits: 2; ai_commits: 1; authors: 8; top_author_share: 0.286; loc: 1038; decision_points: 180; max_ccn: 15; commit_percentile: 0.9991; complexity_percentile: 0.9981
  - [src/main/webapp/app/iris/overview/services/iris-chat.service.ts:1299](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/iris/overview/services/iris-chat.service.ts#L1299-L1326): IrisChatService.next: cyclomatic complexity 15
  - [src/main/webapp/app/iris/overview/services/iris-chat.service.ts:784](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/iris/overview/services/iris-chat.service.ts#L784-L815): IrisChatService.handleMessageWebsocketPayload: cyclomatic complexity 13
  - [src/main/webapp/app/iris/overview/services/iris-chat.service.ts:696](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/iris/overview/services/iris-chat.service.ts#L696-L731): IrisChatService.handleWebsocketMessage: cyclomatic complexity 12

### 9. typescript/modeling ⇄ typescript/text: 3× hidden coupling

Pain **13.56** (18 commits) · hidden_coupling · 6 files · modules: typescript/modeling, typescript/text

> **Assessment** (claude-opus-5-5): Three pairs of parallel modeling/text components (assessment editors, exercise update forms, student submission views) co-change in 8, 5 and 6 commits with confidence 0.6–0.83, despite no direct dependency. The excerpts show each pair injecting nearly identical service sets (ComplaintService, SubmissionService, ExampleSubmissionApi, AthenaService; ExerciseUpdateWarningService, ExerciseGroupService, CourseManagementService; ParticipationWebsocketService, AccountService), and the outlines show duplicated methods like canOverride (complexity 7 in both) and onSaveError. Fixing it is worthwhile because 18 commits in the window touched this area, and any shared workflow change must currently be made twice.
>
> **Suggested fix:** Extract the shared assessment logic into a common base or service in a shared assessment module, starting with the duplicated canOverride check and the complaint, Athena-suggestion and submission-locking handling. Have both ModelingAssessmentEditorComponent and TextSubmissionAssessmentComponent delegate to it, then apply the same approach to the update components' save and onSaveError flows.

> - The modeling assessment editor injects the complaint, submission, example-submission and Athena services. ([modeling-assessment-editor.component.ts:91-95](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/modeling/manage/assess/modeling-assessment-editor/modeling-assessment-editor.component.ts#L91-L95))
> - The text assessment component injects the same complaint, submission, example-submission and Athena services, indicating duplicated workflow logic. ([text-submission-assessment.component.ts:80-83](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/text/manage/assess/submission-assessment/text-submission-assessment.component.ts#L80-L83))
> - The text exercise update component depends on the same exercise-update infrastructure as the modeling one. ([text-exercise-update.component.ts:95-99](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/text/manage/text-exercise/update/text-exercise-update.component.ts#L95-L99))
> - The modeling submission view implements the same interfaces and websocket participation handling as the text editor. ([modeling-submission.component.ts:78-83](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/modeling/overview/modeling-submission/modeling-submission.component.ts#L78-L83))

- **modeling-assessment-editor/modeling-assessment-editor.component.ts and submission-assessment/text-submission-assessment.component.ts changed together in 8 commits without a direct dependency**
  - cochanges: 8; confidence: 0.8; commits_a: 10; commits_b: 11; cross_stack: False
  - [src/main/webapp/app/modeling/manage/assess/modeling-assessment-editor/modeling-assessment-editor.component.ts:81](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/modeling/manage/assess/modeling-assessment-editor/modeling-assessment-editor.component.ts#L81-L716): changed together 8×
  - [src/main/webapp/app/text/manage/assess/submission-assessment/text-submission-assessment.component.ts:75](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/text/manage/assess/submission-assessment/text-submission-assessment.component.ts#L75-L659): changed together 8×
- **update/modeling-exercise-update.component.ts and update/text-exercise-update.component.ts changed together in 5 commits without a direct dependency**
  - cochanges: 5; confidence: 0.833; commits_a: 9; commits_b: 6; cross_stack: False
  - [src/main/webapp/app/modeling/manage/update/modeling-exercise-update.component.ts:104](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/modeling/manage/update/modeling-exercise-update.component.ts#L104-L447): changed together 5×
  - [src/main/webapp/app/text/manage/text-exercise/update/text-exercise-update.component.ts:91](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/text/manage/text-exercise/update/text-exercise-update.component.ts#L91-L317): changed together 5×
- **modeling-submission/modeling-submission.component.ts and text-editor/text-editor.component.ts changed together in 6 commits without a direct dependency**
  - cochanges: 6; confidence: 0.6; commits_a: 12; commits_b: 10; cross_stack: False
  - [src/main/webapp/app/modeling/overview/modeling-submission/modeling-submission.component.ts:78](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/modeling/overview/modeling-submission/modeling-submission.component.ts#L78-L843): changed together 6×
  - [src/main/webapp/app/text/overview/text-editor/text-editor.component.ts:78](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/text/overview/text-editor/text-editor.component.ts#L78-L566): changed together 6×

### 10. java/core ⇄ typescript/foundation: 3× hidden coupling

Pain **9.08** (12 commits) · hidden_coupling · 5 files · modules: java/core, typescript/foundation

> **Assessment** (claude-opus-5-5): The server enum `Feature` (Java) and the client enum `FeatureToggle` in feature-toggle.service.ts are hand-maintained duplicates of the same feature list; they changed together in 5 of 5 client commits (confidence 1.0), and `Constants.java` mirrors validation limits in TypeScript constants (7 co-changes). Every new feature flag or limit requires a synchronized manual edit across stacks, and the lists already diverge (e.g. `AtlasML`, `Memiris`, `SmartQuizzes` appear only in the Java excerpt), so this is worth fixing.
>
> **Suggested fix:** Generate the TypeScript `FeatureToggle` enum and the input-length constants from the Java `Feature` enum and `Constants` at build time (or expose them via the existing feature-toggle/profile-info endpoint), and delete the hand-written TypeScript copies.

> - The server defines the feature list as a Java enum including flags like AtlasML and Memiris. ([Feature.java:6-9](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/core/service/feature/Feature.java#L6-L9))
> - The client re-declares the same feature names as a string enum by hand. ([feature-toggle.service.ts:13-27](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/foundation/feature-toggle/feature-toggle.service.ts#L13-L27))
> - Constants.java explicitly documents that its username/password limits must be kept manually in sync with a TypeScript file. ([Constants.java:14-21](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/core/config/Constants.java#L14-L21))

- **feature/FeatureToggleService.java and feature-toggle/feature-toggle.service.ts changed together in 5 commits across server and client**
  - cochanges: 5; confidence: 1.0; commits_a: 13; commits_b: 5; cross_stack: True
  - [src/main/java/de/tum/cit/aet/artemis/core/service/feature/FeatureToggleService.java:26](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/core/service/feature/FeatureToggleService.java#L26-L291): changed together 5×
  - [src/main/webapp/app/foundation/feature-toggle/feature-toggle.service.ts:13](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/foundation/feature-toggle/feature-toggle.service.ts#L13-L32): changed together 5×
- **feature/Feature.java and feature-toggle/feature-toggle.service.ts changed together in 5 commits across server and client**
  - cochanges: 5; confidence: 1.0; commits_a: 6; commits_b: 5; cross_stack: True
  - [src/main/java/de/tum/cit/aet/artemis/core/service/feature/Feature.java:6](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/core/service/feature/Feature.java#L6-L9): changed together 5×
  - [src/main/webapp/app/foundation/feature-toggle/feature-toggle.service.ts:13](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/foundation/feature-toggle/feature-toggle.service.ts#L13-L32): changed together 5×
- **config/Constants.java and constants/input.constants.ts changed together in 7 commits across server and client**
  - cochanges: 7; confidence: 0.583; commits_a: 29; commits_b: 12; cross_stack: True
  - [src/main/java/de/tum/cit/aet/artemis/core/config/Constants.java:8](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/java/de/tum/cit/aet/artemis/core/config/Constants.java#L8-L821): changed together 7×
  - [src/main/webapp/app/foundation/constants/input.constants.ts:1](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/src/main/webapp/app/foundation/constants/input.constants.ts#L1-L40): changed together 7×

## Modules

| module | purpose | files | LOC | commits | fan-in | fan-out | role |
|---|---|---:|---:|---:|---:|---:|---|
| java/hyperion | AI agent-driven generation of programming exercise content with staged runs, critics and verification. | 410 | 41,892 | 199 | 4 | 19 |  |
| java/core | Shared infrastructure: authorization, security tokens, files, Hazelcast, websockets, metrics, config validation, utilities. | 529 | 28,558 | 372 | 32 | 25 | foundation |
| java/programming | Programming exercises: creation, repositories, grading, validation, export/import, build logs, participations. | 260 | 24,395 | 327 | 21 | 21 |  |
| typescript/exercise | Shared exercise features: teams, feedback, participations, headers, version history, file synchronization. | 199 | 21,790 | 304 | 25 | 20 |  |
| typescript/programming | Programming exercises: configuration, online code editor, submissions, build status and consistency checks. | 192 | 21,738 | 278 | 17 | 18 |  |
| typescript/course | Course overview, creation and management, sidebar, enrollment requests and participant scores. | 157 | 20,362 | 259 | 26 | 29 |  |
| java/exercise | Generic exercise model, participations, submissions, teams, versions, reviews and problem statement rendering. | 248 | 19,985 | 333 | 26 | 24 |  |
| typescript/communication | Course messaging: conversations, posts, message editor, FAQs and link previews. | 119 | 16,133 | 152 | 9 | 14 |  |
| java/assessment | Results, feedback, complaints, score calculation and assessment workflows for submissions. | 216 | 15,987 | 190 | 21 | 17 |  |
| typescript/exam | Exam setup, student and exercise group management, participation and result summaries. | 134 | 15,903 | 152 | 14 | 17 |  |
| java/atlas | Competencies, learning paths, progress tracking and an AI agent for competency mapping. | 215 | 15,010 | 259 | 16 | 15 |  |
| java/exam | Exams and student exams: creation, import, access, rooms and seat distribution, deletion. | 201 | 14,023 | 260 | 18 | 18 |  |
| java/iris | Iris AI tutor chat sessions via Pyris, struggle interventions and admin dashboard. | 261 | 12,300 | 275 | 12 | 16 |  |
| java/lecture | Lectures and units, attachments, videos, slide splitting and content processing/ingestion. | 149 | 12,215 | 194 | 18 | 11 |  |
| typescript/lecture | Lecture and lecture unit editing with autosave, attachments, videos and PDF operations. | 81 | 12,124 | 143 | 7 | 13 |  |
| java/quiz | Quiz exercises and question types, submissions, statistics, import and question progress. | 215 | 11,565 | 205 | 12 | 13 |  |
| java/account | User accounts: creation, profile and email changes, OIDC login, admin management, deletion and data cleanup. | 150 | 11,455 | 182 | 26 | 16 |  |
| typescript/admin | Administration screens: user and organization management, metrics, audits, notifications, data exports. | 127 | 11,420 | 128 | 10 | 14 |  |
| typescript/quiz | Quiz exercise editing, question types, participation and course training quizzes. | 115 | 11,198 | 121 | 7 | 13 |  |
| java/communication | Course messaging: channels, conversations, posts, answers, mentions and link previews. | 152 | 10,880 | 133 | 22 | 12 |  |
| java/admin | Admin tools: statistics, data exports, cleanup jobs, vulnerability checks, build queue and LLM token usage. | 143 | 10,540 | 139 | 12 | 22 |  |
| typescript/core | App shell: navbar, auth, HTTP interceptors, layouts, landing, legal pages and global search. | 115 | 10,476 | 188 | 30 | 14 | foundation |
| typescript/hyperion | AI-assisted exercise generation, problem statement checks, quiz pools and exercise variants. | 64 | 9,618 | 28 | 8 | 13 |  |
| java/course | Course entities, management, access, overview, statistics, reset, deletion and material import. | 148 | 9,534 | 122 | 27 | 23 |  |
| typescript/shared | Shared UI components like table views, image cropper and resizable panels. | 108 | 8,751 | 107 | 24 | 12 |  |
| java/localvc | Built-in Git hosting: repository serving, push hooks and processing, access tokens and logs. | 78 | 7,633 | 150 | 14 | 10 |  |
| typescript/packages | Reusable UI component library: selects, autocomplete, date picker, number input, charts. | 137 | 7,609 | 79 | 0 | 0 |  |
| java/localci | Integrated CI: build job queue management, triggers, result processing and feedback creation. | 101 | 7,588 | 60 | 11 | 12 |  |
| typescript/assessment | Grading scales, bonus strategies, assessment dashboards and complaint lists for tutors and instructors. | 71 | 7,570 | 69 | 13 | 14 |  |
| java/globalsearch | Global search indexing in Weaviate with chunking, access filtering, outbox dispatch and index rebuilds. | 103 | 7,535 | 75 | 9 | 13 |  |
| typescript/atlas | Competency management, progress tracking, exercise links and an agent chat assistant. | 85 | 7,327 | 93 | 10 | 18 |  |
| java/notification | Email, push, group and course notifications, settings, scheduling and mail retry. | 164 | 6,580 | 126 | 20 | 13 |  |
| java/buildagent | Runs programming build jobs from a shared queue in Docker or Kubernetes containers. | 55 | 6,312 | 65 | 6 | 7 |  |
| typescript/iris | Iris AI chatbot sessions, chat service, citations, onboarding and settings. | 56 | 6,102 | 143 | 7 | 9 |  |
| typescript/tutorialgroup | Tutorial groups and sessions management, registration CSV import and detail views. | 56 | 5,881 | 86 | 3 | 9 |  |
| typescript/foundation | Base utilities: alerts, websockets, pipes, constants, feature toggles, routing helpers, validators. | 112 | 5,266 | 103 | 32 | 12 | foundation |
| typescript/account | User registration, activation, password reset, passkeys, SSH keys, tokens and personal settings. | 95 | 4,799 | 72 | 21 | 11 |  |
| typescript/modeling | Modeling exercises using the Apollon diagram editor: submission, assessment, configuration. | 39 | 4,499 | 66 | 7 | 12 |  |
| java/tutorialgroup | Tutorial groups, sessions, schedules, free periods, configuration and their channels. | 54 | 4,397 | 48 | 8 | 6 |  |
| typescript/editor | Monaco-based code editor and markdown editor with formatting actions. | 70 | 4,189 | 63 | 13 | 5 |  |
| java/plagiarism | Plagiarism detection, continuous checks, comparisons and plagiarism case handling with posts. | 71 | 4,125 | 38 | 12 | 10 |  |
| java/text | Text exercises: creation, submissions, text block assessment, feedback, import and export. | 55 | 4,111 | 57 | 12 | 13 |  |
| typescript/text | Text exercises: editor, configuration, assessment and tutor effort statistics. | 33 | 3,454 | 47 | 8 | 12 |  |
| java/modeling | Modeling exercises: diagrams, submissions, assessment, feedback, import and Apollon diagrams. | 49 | 3,242 | 70 | 11 | 12 |  |
| java/lti | LTI 1.3 integration: launches, deep linking, dynamic registration and platform configuration. | 46 | 2,887 | 25 | 8 | 10 |  |
| java/aiworker | Supervises AI worker processes running in Docker sandboxes, with registry, transport and cost tracking. | 45 | 2,758 | 36 | 3 | 3 |  |
| typescript/localci | Local CI build queue, build agents, job details, logs and statistics. | 28 | 2,459 | 24 | 4 | 7 |  |
| java/fileupload | File upload exercises: creation, import, submissions, assessment and export. | 39 | 2,436 | 68 | 9 | 12 |  |
| typescript/fileupload | File upload exercises: editing, student submission and assessment. | 18 | 2,324 | 42 | 5 | 12 |  |
| typescript/config | ESLint rules and client build/configuration files. | 23 | 2,278 | 26 | 0 | 0 |  |
| typescript/plagiarism | Plagiarism checks, comparison split views, and instructor case management. | 36 | 2,243 | 18 | 7 | 9 |  |
| typescript/presentation | Presentation assessments: creation dialogs, rubric editor and presenter selection. | 23 | 2,196 | 7 | 1 | 6 |  |
| java/deimos | Batch LLM analysis of participation snapshots and diffs using prompt templates. | 38 | 1,947 | 2 | 2 | 7 |  |
| typescript/notification | Course notification service, overview UI and typed notification payloads. | 21 | 1,674 | 27 | 4 | 7 |  |
| java/videosource | Video source integration with TUM Live/GoCast bindings, recordings and YouTube URLs. | 32 | 1,602 | 21 | 3 | 3 |  |
| java/athena | Connects to the Athena service for automatic feedback suggestions on submissions. | 31 | 1,470 | 23 | 7 | 11 |  |
| java/jenkins | Jenkins integration: build plan and job creation, pipeline scripts, triggers and results. | 18 | 1,200 | 19 | 2 | 4 |  |
| typescript/calendar | Course calendar with desktop and mobile views, event filtering, details and subscriptions. | 17 | 1,187 | 3 | 9 | 3 |  |
| typescript/lti | LTI 1.3 launches, deep linking, dynamic registration and online course listing. | 12 | 719 | 1 | 4 | 7 |  |
| typescript/(root files) | Application root component and app-wide feature and profile flag definitions. | 4 | 553 | 28 | 25 | 13 |  |
| java/calendar | Calendar events for exams, lectures and exercises, plus calendar subscription feeds. | 10 | 460 | 4 | 5 | 12 |  |
| typescript/localvc | Views for local version control repositories and commit history. | 2 | 378 | 4 | 1 | 6 |  |
| java/(root files) | Application entry point and OpenAPI documentation configuration. | 2 | 367 | 5 | 1 | 1 |  |
| typescript/sharing | Import and export of exercises through an external sharing platform. | 3 | 260 | 0 | 2 | 5 |  |
| typescript/videosource | Binding courses to GoCast video sources with approval status. | 5 | 243 | 0 | 1 | 2 |  |
| typescript/logos | LLM selection modal and AI mode selector components. | 4 | 134 | 8 | 5 | 3 |  |
| java/uk | Resolver for LTI 1.3 initiating login requests. | 1 | 97 | 1 | 1 | 0 |  |
| typescript/aiworker | Single view listing or managing AI worker instances. | 1 | 55 | 0 | 1 | 1 |  |
| java/config | Disables Redis auto-configuration. | 1 | 18 | 0 | 1 | 1 |  |
| java/org | Single ExceptionUtils helper class placed in an org package. | 1 | 5 | 1 | 0 | 0 |  |

## How this report was made

Everything above comes from deterministic analysis: tree-sitter parsing, import resolution, git history (renames followed, merges, bots and commits touching more than 50 files excluded) and graph algorithms. The LLM (claude-opus-5-5) only annotates the top issues and describes modules; it never changes the ranking. LLM answers: 12, cost $0.50, 39/39 cited claims verified verbatim against the source.
