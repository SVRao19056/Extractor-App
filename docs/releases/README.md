# Releases

A release is a new branch named `<environment>-<YYYYMMDD>-<NN>`, for example `dev-20261226-01`. Environments are `dev`,
`test`, `staging` and `prod`; `NN` counts that environment's releases on that day. The branch holds the released code
and its report, `docs/releases/<label>.md`. Release branches are never changed or reused.

```
python scripts/release.py report dev           preview the report; changes nothing
python scripts/release.py create dev           create the release branch and report locally
python scripts/release.py create dev --push    the same, and push the branch
python scripts/release.py create test --source dev-20261226-01 --push     promote an earlier release
```

The report lists what is `Merged` in the [feature](../features/README.md), [enhancement](../enhancements/README.md) and
[defect](../defects/README.md) records and was not in the previous release **of the same environment**, plus open defects.
The first release of an environment lists everything.

A release labels code; it does not install it or change a database. To return to an earlier release, check out its
branch, and restore a database backup if a migration ran after it.
