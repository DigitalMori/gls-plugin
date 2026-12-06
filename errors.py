from app.core.exceptions import BusinessRuleViolationError, DomainValidationError, EntityNotFoundError


class GlsNotConfiguredError(BusinessRuleViolationError):
    pass


class GlsShipmentError(DomainValidationError):
    pass


class GlsShipmentNotFoundError(EntityNotFoundError):
    pass
