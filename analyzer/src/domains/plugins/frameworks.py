"""Framework plugins. They tag files whose place is decided by the framework rather than by the domain
(configuration, wiring, entry points), so the detectors never report those as domain violations, and mark
persistent entities, which the report shows as the data a domain owns."""

from __future__ import annotations

import re

from .base import FrameworkPlugin


def _rx(*ps: str) -> re.Pattern:
    return re.compile("|".join(ps), re.M)


class SpringPlugin(FrameworkPlugin):
    name, version, languages = "spring", 1, ("java",)
    INFRA = _rx(r"^@(Configuration|SpringBootApplication|EnableWebSecurity|ControllerAdvice|RestControllerAdvice|Aspect)\b",
                r"\bimplements\s+(WebMvcConfigurer|Filter|HandlerInterceptor)\b")
    ENTITY = _rx(r"^@(Entity|MappedSuperclass|Embeddable)\b")
    API = _rx(r"^@(RestController|Controller)\b")

    def tags(self, facts, text):
        out = []
        if self.INFRA.search(text):
            out.append("infrastructure")
        if self.ENTITY.search(text):
            out.append("entity")
        if self.API.search(text):
            out.append("api")
        return out


class AngularPlugin(FrameworkPlugin):
    name, version, languages = "angular", 1, ("typescript",)
    WIRING = _rx(r"@NgModule\(", r"\bRoutes\s*=\s*\[", r"\bprovideRouter\(", r"bootstrapApplication\(")

    def tags(self, facts, text):
        return ["infrastructure"] if self.WIRING.search(text) or facts.path.endswith((".routes.ts", "app.config.ts")) else []


class NestPlugin(FrameworkPlugin):
    name, version, languages = "nestjs", 1, ("typescript",)
    WIRING = _rx(r"@Module\(\s*\{", r"NestFactory\.create\(")

    def tags(self, facts, text):
        return ["infrastructure"] if self.WIRING.search(text) else []


class ReactPlugin(FrameworkPlugin):
    """Backstage-style plugin wiring: createPlugin / createBackendModule / app routes are integration points."""

    name, version, languages = "react", 1, ("typescript",)
    WIRING = _rx(r"\bcreate(Backend)?Plugin\(", r"\bcreateBackendModule\(", r"\bcreateApp\(", r"\bcreateExtension\(", r"<FlatRoutes\b")

    def tags(self, facts, text):
        return ["infrastructure"] if self.WIRING.search(text) else []


class DjangoPlugin(FrameworkPlugin):
    name, version, languages = "django", 1, ("python",)
    ENTITY = _rx(r"\(\s*models\.Model\s*\)", r"__tablename__\s*=")

    def tags(self, facts, text):
        out = []
        if facts.path.endswith(("settings.py", "urls.py", "wsgi.py", "asgi.py", "apps.py", "admin.py")):
            out.append("infrastructure")
        if self.ENTITY.search(text):
            out.append("entity")
        return out


class SymfonyPlugin(FrameworkPlugin):
    """Symfony and Shopware: bundles, kernels, DI extensions, compiler passes and migrations are wiring; Shopware DAL
    entity definitions and Doctrine entities are the data a domain owns."""

    name, version, languages = "symfony", 1, ("php",)
    INFRA_PATH = re.compile(r"(^|/)(Migration|Migrations|DependencyInjection|CompilerPass|Command|Test|DevOps)/|(Bundle|Kernel|Extension|Subscriber|Configuration)\.php$")
    ENTITY = _rx(r"\bextends\s+EntityDefinition\b", r"#\[ORM\\Entity", r"@ORM\\Entity", r"#\[Entity\(")
    API = _rx(r"#\[Route\(", r"\bextends\s+(AbstractController|StorefrontController)\b")

    def tags(self, facts, text):
        out = []
        if self.INFRA_PATH.search(facts.path):
            out.append("infrastructure")
        if self.ENTITY.search(text):
            out.append("entity")
        if self.API.search(text):
            out.append("api")
        return out
