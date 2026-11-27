# Contracts: menu file key and menu API field

## Menu file (`kind: Menu`)

New optional key on any item under `spec.data` or `children.data`:

| Key | Type | Default | Effect |
|-----|------|---------|--------|
| `collapsed` | boolean | `false` | On a nested group in the object section, the group starts collapsed when the user opens its top-level item. No effect elsewhere. |

```yaml
---
apiVersion: infrahub.app/v1
kind: Menu
spec:
  data:
    - namespace: Sdwan
      name: Features
      label: Features
      children:
        data:
          - namespace: Sdwan
            name: SystemFeatures
            label: System features
            collapsed: true
            children:
              data:
                - namespace: Sdwan
                  name: Ntp
                  label: NTP
                  kind: SdwanNtp
```

Menu files without the key load and render as before.

## `GET /api/menu`

`MenuItemList` gains one field, present at every depth:

```json
{
  "identifier": "SdwanSystemFeatures",
  "label": "System features",
  "collapsed": true,
  "children": [ ... ]
}
```

- Type: boolean. Default: `false`.
- Additive change. Existing clients ignore it.

## UI behavior contract

When the user opens a top-level object menu item:

1. Every nested group with `collapsed: false` is expanded.
2. Every nested group with `collapsed: true` is collapsed, unless it holds the current page.
3. Every group that holds the current page is expanded, at every depth.
4. The chevron toggles any group. Closing the popover discards the toggles.
