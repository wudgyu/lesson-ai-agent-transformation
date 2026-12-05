# Runbook: Dependency Conflict

## Symptoms
- `NoSuchMethodError` or `AbstractMethodError` at runtime
- the same artifact appears with multiple versions in `mvn dependency:tree`

## Verify
1. Run `mvn dependency:tree -Dincludes=com.example:inventory-client`.
2. Find the nearest dependency management entry.
3. Reproduce with the exact runtime classpath.

## Mitigate
- Pin one version in the parent POM.
- Add an integration test that loads the affected class.
