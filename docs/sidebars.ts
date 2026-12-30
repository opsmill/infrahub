import type { SidebarsConfig } from '@docusaurus/plugin-content-docs';

import { generateInfrahubReleaseSidebar } from './sidebar-releases';

// NOTE: External "↗" links below are stubbed with https://TODO-FILL-IN-*.example.com
// URLs. Replace each TODO URL with the real destination before merging this PR.
//
// V3 navigation structure (Phase 2 nav restructure). For unmigrated content,
// sidebar entries point at existing legacy `topics/X` and `guides/X` paths so
// no URLs change. New top-level landing pages and empty sub-categories use
// `generated-index` until real landing/hub pages are authored. NEW pages
// referenced in the recommendation docs (About Objects, Build a generator,
// Write a Jinja2 transformation, etc.) are intentionally omitted from the
// sidebar until the per-feature migration PRs add them.
//
// Top-level "section" entries are non-collapsible categories — gives them
// real menu-link styling without custom CSS.

const sidebars: SidebarsConfig = {
  docsSidebar: [
    'home',

    {
      type: 'category',
      label: 'Introduction',
      collapsible: false,
      collapsed: false,
      items: [
        {
          type: 'category',
          label: 'Overview',
          collapsible: true,
          collapsed: true,
          items: [
            { type: 'doc', id: 'overview/overview', label: 'What is Infrahub?' },
            { type: 'doc', id: 'overview/concepts', label: 'Key Concepts' },
            { type: 'doc', id: 'overview/architecture', label: 'Architecture' },
            { type: 'doc', id: 'overview/community-vs-enterprise', label: 'Community vs Enterprise' },
          ],
        },
        {
          type: 'category',
          label: 'Get Started',
          collapsible: true,
          collapsed: true,
          items: [
            { type: 'doc', id: 'overview/quickstart', label: 'Quickstart' },
            { type: 'doc', id: 'overview/explore', label: 'Explore Infrahub' },
            { type: 'doc', id: 'overview/next-steps', label: 'Next Steps' },
          ],
        },
        {
          type: 'category',
          label: 'Build with AI',
          link: { type: 'doc', id: 'overview/build-with-ai/index' }, // hub
          items: [
            { type: 'doc', id: 'overview/build-with-ai/setup', label: 'Set up your AI assistant' },
            { type: 'doc', id: 'overview/build-with-ai/working-with-ai', label: 'Work with your assistant' },
          ],
        },
        'faq/faq',
      ],
    },

    {
      type: 'category',
      label: 'Learn',
      collapsible: false,
      collapsed: false,
      items: [
        // Every lab is described in full in the labs catalogue, which also
        // covers labs outside this repository, so there are no per-lab pages
        // here to list.
        { type: 'link', label: 'Infrahub Labs', href: 'https://docs.infrahub.app/labs' },
        {
          type: 'category',
          label: 'Tutorials',
          link: { type: 'doc', id: 'learn/tutorials/overview' }, // hub
          items: [
            'learn/tutorials/build-your-first-schema',
            'learn/tutorials/review-and-merge-a-change',
            'learn/tutorials/groups',
            'learn/tutorials/build-a-check',
            'learn/tutorials/transformations/build-a-jinja2-transformation',
            'learn/tutorials/transformations/build-a-python-transformation',
            'learn/tutorials/generators/build-your-first-generator',
            'learn/tutorials/generators/build-chained-generators',
          ],
        },
      ],
    },

    {
      type: 'category',
      label: 'Schema & Data',
      collapsible: false,
      collapsed: false,
      link: { type: 'generated-index', slug: 'schema-and-data' },
      items: [
        // ── About Schema ──────────────────────────────────────
        {
          type: 'category',
          label: 'About Schema',
          link: { type: 'doc', id: 'schema/overview' }, // hub
          items: [
            { type: 'doc', id: 'schema/nodes-and-attributes', label: 'Nodes & attributes' },
            { type: 'doc', id: 'schema/namespaces', label: 'Namespaces' },
            { type: 'doc', id: 'schema/relationships', label: 'Relationships' },
            { type: 'doc', id: 'schema/generics-and-inheritance', label: 'Generics & inheritance' },
            { type: 'doc', id: 'schema/branch-awareness', label: 'Branch awareness' },
            { type: 'doc', id: 'schema/hierarchy', label: 'Hierarchy' },
            { type: 'doc', id: 'schema/extensions', label: 'Schema extensions' },
          ],
        },
        // ── Schema operations ─────────────────────────────────
        {
          type: 'category',
          label: 'Schema operations',
          link: { type: 'generated-index' },
          items: [
            { type: 'doc', id: 'schema/build-your-schema', label: 'Build your schema with AI' },
            { type: 'doc', id: 'schema/create-and-load', label: 'Create and load schema' },
            { type: 'doc', id: 'schema/migration', label: 'Rename, clear or remove schema elements' },
            {
              type: 'category',
              label: 'Schema changes and migrations',
              link: { type: 'doc', id: 'schema/schema-changes' }, // hub
              items: [
                { type: 'doc', id: 'schema/stage-a-schema-change', label: 'Stage and apply a schema' },
                { type: 'doc', id: 'schema/view-schema-migrations', label: 'View schema migrations' },
                { type: 'doc', id: 'schema/recover-a-stopped-apply', label: 'Recover a stopped apply' },
              ],
            },
            { type: 'doc', id: 'schema/export', label: 'Export a schema' },
            { type: 'doc', id: 'schema/marketplace/index', label: 'Marketplace' },
          ],
        },
        // ── Advanced schema features ──────────────────────────
        {
          type: 'category',
          label: 'Advanced schema features',
          link: { type: 'generated-index' },
          items: [
            { type: 'doc', id: 'computed-attributes/overview', label: 'Computed attributes' },
            { type: 'doc', id: 'schema/number-pool', label: 'Number pools' },
            { type: 'doc', id: 'schema/file-object', label: 'File objects' },
          ],
        },
        // ── Display & presentation ────────────────────────────
        {
          type: 'category',
          label: 'Display & presentation',
          link: { type: 'generated-index' },
          items: [
            { type: 'doc', id: 'schema/field-visibility', label: 'Field visibility' },
            { type: 'doc', id: 'schema/display_label', label: 'Display labels' },
            { type: 'doc', id: 'schema/order-weight', label: 'Order weight' },
            { type: 'doc', id: 'schema/default-ordering', label: 'Default ordering' },
            { type: 'doc', id: 'menu/overview', label: 'Menu customization' },
            { type: 'doc', id: 'menu/nested-menus', label: 'Nested menus' },
          ],
        },
        {
          type: 'category',
          label: 'Objects',
          link: { type: 'doc', id: 'objects/overview' }, // hub
          items: [
            { type: 'doc', id: 'objects/create-objects', label: 'Create objects' },
            { type: 'doc', id: 'objects/manage-from-cli', label: 'Manage objects with infrahubctl' },
            { type: 'doc', id: 'objects/load-from-yaml', label: 'Load data using YAML file' },
            { type: 'doc', id: 'objects/import-from-csv', label: 'Import data from CSV' },
            { type: 'doc', id: 'objects/convert-object-kind', label: 'Convert object kind' },
            { type: 'doc', id: 'objects/metadata', label: 'Metadata & lineage' },
          ],
        },
        {
          type: 'category',
          label: 'IPAM',
          link: { type: 'doc', id: 'ipam/overview' },
          items: [
            'ipam/build-your-ipam-schema',
            'ipam/use-namespaces',
            'ipam/allocate-ips-and-prefixes',
            'ipam/query-ipam-data',
            'ipam/plan-changes-on-a-branch',
          ],
        },
        {
          type: 'category',
          label: 'Resource Manager',
          link: { type: 'doc', id: 'resource-manager/overview' }, // hub
          items: [
            'resource-manager/allocate-ip-address',
            'resource-manager/allocate-ip-prefix',
            'resource-manager/allocate-number',
            'resource-manager/track-existing-numbers',
            'resource-manager/allocate-numbers-per-scope',
            'resource-manager/weighted-allocation',
          ],
        },
        {
          type: 'category',
          label: 'Groups',
          link: { type: 'doc', id: 'groups/overview' }, // hub
          items: [
            'groups/create',
            'groups/add-members',
            'groups/remove-members',
            'groups/delete',
            'groups/query-members',
            'groups/use-in-automation',
          ],
        },
        {
          type: 'category',
          label: 'Profiles',
          link: { type: 'doc', id: 'profiles/overview' }, // hub
          items: [
            'profiles/priority-and-inheritance',
            'profiles/create',
            'profiles/assign',
            'profiles/override-values',
            'profiles/update',
            'profiles/use-multiple',
          ],
        },
        {
          type: 'category',
          label: 'Object Templates',
          link: { type: 'doc', id: 'object-templates/overview' }, // hub
          items: [
            { type: 'doc', id: 'object-templates/use', label: 'Use object templates' },
            { type: 'doc', id: 'object-templates/import-from-netbox', label: 'Import from NetBox device types' },
            { type: 'doc', id: 'object-templates/with-profiles', label: 'Assign Profiles to a template' },
            { type: 'doc', id: 'object-templates/allocate-resources-from-pools', label: 'Allocate resources from pools' },
          ],
        },
        {
          type: 'category',
          label: 'Graph Traversal',
          link: { type: 'doc', id: 'graph-traversal/overview' }, // hub
          items: [
            'graph-traversal/trace-a-path',
            'graph-traversal/analyze-dependencies',
            'graph-traversal/query-with-graphql',
          ],
        },
        { type: 'doc', id: 'schema/analyze-your-data', label: 'Analyze your data' },
      ],
    },

    {
      type: 'category',
      label: 'Branches & Change Control',
      collapsible: false,
      collapsed: false,
      link: { type: 'generated-index', slug: 'branches-and-change-control' },
      items: [
        {
          type: 'category',
          label: 'Immutable History',
          link: { type: 'doc', id: 'immutable-history/overview' }, // hub
          items: ['immutable-history/query-historical-data'],
        },
        {
          type: 'category',
          label: 'Branches',
          link: { type: 'doc', id: 'branches/overview' }, // hub
          items: [
            'branches/create',
            'branches/merge',
            'branches/rebase',
            'branches/delete',
            'branches/resolve-conflicts',
            'branches/parallel-branches',
            'branches/branch-agnostic-data',
          ],
        },
        {
          type: 'category',
          label: 'Proposed Changes',
          link: { type: 'doc', id: 'proposed-changes/overview' }, // hub
          items: [
            'proposed-changes/lifecycle',
            'proposed-changes/review-and-stamp',
            { type: 'doc', id: 'proposed-changes/review-schema-changes', label: 'Review schema changes' },
            'proposed-changes/resolve-conflict',
          ],
        },
        {
          type: 'category',
          label: 'Checks & Validation',
          link: { type: 'doc', id: 'checks/overview' }, // hub
          items: [
            { type: 'doc', id: 'checks/run-check-definition', label: 'Run a check definition' },
          ],
        },
        { type: 'doc', id: 'testing-framework/overview', label: 'Testing Framework' },
        { type: 'doc', id: 'change-approval/change-approval-workflow', label: 'Change Approval Policy' },
        {
          type: 'category',
          label: 'Git Integration',
          link: { type: 'doc', id: 'git-integration/overview' }, // hub
          items: [
            { type: 'doc', id: 'git-integration/connect-repository', label: 'Connect a repository' },
            { type: 'doc', id: 'git-integration/infrahub-yml', label: 'infrahub.yml configuration' },
            { type: 'doc', id: 'git-integration/branch-synchronization', label: 'Branch synchronization' },
            { type: 'doc', id: 'git-integration/develop-changes', label: 'Develop changes' },
            { type: 'doc', id: 'git-integration/multi-environment', label: 'Multiple environments' },
            { type: 'doc', id: 'git-integration/promote-between-environments', label: 'Promote between environments' },
          ],
        },
      ],
    },

    {
      type: 'category',
      label: 'Design & Integrate',
      collapsible: false,
      collapsed: false,
      link: { type: 'generated-index', slug: 'automation-and-outputs' },
      items: [
        {
          type: 'category',
          label: 'Generators',
          link: { type: 'doc', id: 'generators/overview' }, // hub
          items: [
            { type: 'doc', id: 'generators/build', label: 'Build a generator' },
            { type: 'doc', id: 'generators/remove', label: 'Remove a generator' },
            { type: 'doc', id: 'generators/modular', label: 'Modular generators' },
            { type: 'doc', id: 'generators/modular-best-practices', label: 'Modular generator best practices' },
          ],
        },
        {
          type: 'category',
          label: 'Transformations',
          link: { type: 'doc', id: 'transformations/overview' }, // hub
          items: [
            { type: 'doc', id: 'transformations/jinja2', label: 'Jinja2' },
            { type: 'doc', id: 'transformations/python', label: 'Python' },
          ],
        },
        {
          type: 'category',
          label: 'Artifacts',
          link: { type: 'doc', id: 'artifacts/overview' }, // hub
          items: [
            { type: 'doc', id: 'artifacts/use', label: 'Use artifacts' },
            { type: 'doc', id: 'artifacts/content-composition', label: 'Artifact content composition' },
          ],
        },
        {
          type: 'category',
          label: 'Artifact & File Storage',
          link: { type: 'doc', id: 'artifact-file-storage/overview' }, // hub (renamed from "Object Storage")
          items: [
            { type: 'doc', id: 'artifact-file-storage/configure', label: 'Configure storage' },
            { type: 'doc', id: 'artifact-file-storage/encryption', label: 'Encrypt stored files' },
          ],
        },
        {
          type: 'category',
          label: 'Events',
          link: { type: 'doc', id: 'events/overview' }, // hub
          items: [
            { type: 'doc', id: 'events/event-system', label: 'Event system' },
            { type: 'doc', id: 'events/event-rules', label: 'Event rules' },
            { type: 'doc', id: 'events/event-actions', label: 'Event actions' },
          ],
        },
        {
          type: 'category',
          label: 'Webhooks',
          link: { type: 'doc', id: 'webhooks/overview' }, // hub
          items: [
            { type: 'doc', id: 'webhooks/create', label: 'Create a webhook' },
            { type: 'doc', id: 'webhooks/custom-transformation', label: 'Webhook with custom Transformation' },
          ],
        },
        {
          type: 'category',
          label: 'Integrations',
          link: { type: 'generated-index', slug: 'integrations-overview' },
          items: [
            { type: 'link', label: 'Ansible Integration ↗', href: 'https://docs.infrahub.app/ansible' },
            { type: 'link', label: 'Nornir Integration ↗', href: 'https://docs.infrahub.app/nornir' },
            { type: 'link', label: 'Infrahub Sync ↗', href: 'https://docs.infrahub.app/sync' },
          ],
        },
      ],
    },

    {
      type: 'category',
      label: 'Deployment & Management',
      collapsible: false,
      collapsed: false,
      link: { type: 'generated-index', slug: 'deployment-and-management' },
      items: [
        // ── Install & configure ──────────────────────────────────────────────
        {
          type: 'category',
          label: 'Install & configure',
          collapsible: true,
          collapsed: true,
          link: { type: 'generated-index' },
          items: [
            { type: 'doc', id: 'deploy-manage/install-configure/hardware-requirements', label: 'Hardware requirements' },
            // Installation hub + spokes (PR 2)
            {
              type: 'category',
              label: 'Installation',
              link: { type: 'doc', id: 'deploy-manage/install-configure/install/overview' },
              items: [
                { type: 'doc', id: 'deploy-manage/install-configure/install/community', label: 'Community' },
                { type: 'doc', id: 'deploy-manage/install-configure/install/enterprise', label: 'Enterprise' },
                { type: 'doc', id: 'deploy-manage/install-configure/install/enterprise-own-neo4j', label: 'Enterprise with your own Neo4j' },
                { type: 'doc', id: 'deploy-manage/install-configure/install/observability-stack', label: 'Observability stack' },
              ],
            },
            // Production Deployment hub + HA spoke (PR 3)
            {
              type: 'category',
              label: 'Production deployment',
              link: { type: 'doc', id: 'deploy-manage/install-configure/production-deployment/overview' },
              items: [
                { type: 'doc', id: 'deploy-manage/install-configure/production-deployment/high-availability', label: 'High availability' },
                { type: 'doc', id: 'deploy-manage/install-configure/production-deployment/private-ca', label: 'Private CA' },
                { type: 'doc', id: 'deploy-manage/install-configure/production-deployment/non-root', label: 'Non-root user' },
                { type: 'doc', id: 'deploy-manage/install-configure/production-deployment/container-image-variants', label: 'Container image variants' },
              ],
            },
            // Configure Infrahub (PR 4)
            { type: 'doc', id: 'deploy-manage/install-configure/configure-infrahub', label: 'Configure Infrahub' },
            { type: 'doc', id: 'deploy-manage/install-configure/performance-tuning', label: 'Tune performance' },
            // Configuration reference — stays in reference/, cross-linked here (PR 4)
            { type: 'ref', id: 'reference/configuration', label: 'Configuration reference' },
          ],
        },
        // ── Run & observe ────────────────────────────────────────────────────
        {
          type: 'category',
          label: 'Run & observe',
          collapsible: true,
          collapsed: true,
          link: { type: 'generated-index' },
          items: [
            // Tasks (PRs 5/6/7)
            { type: 'doc', id: 'deploy-manage/run-observe/tasks', label: 'Tasks' },
            // Activity Log (PRs 5/6/7)
            { type: 'doc', id: 'deploy-manage/run-observe/activity-log', label: 'Activity log' },
            // Telemetry (PRs 5/6/7)
            { type: 'doc', id: 'deploy-manage/run-observe/telemetry', label: 'Telemetry' },
            { type: 'doc', id: 'deploy-manage/run-observe/metrics', label: 'Metrics' },
            { type: 'doc', id: 'deploy-manage/run-observe/own-monitoring', label: 'Your own monitoring' },
            // Log Forwarding hub + spoke (PR 8)
            {
              type: 'category',
              label: 'Log forwarding',
              link: { type: 'doc', id: 'deploy-manage/run-observe/log-forwarding/overview' },
              items: [
                { type: 'doc', id: 'deploy-manage/run-observe/log-forwarding/configure-log-forwarding', label: 'Configure log forwarding' },
              ],
            },
          ],
        },
        // ── Maintain & upgrade ───────────────────────────────────────────────
        {
          type: 'category',
          label: 'Maintain & upgrade',
          collapsible: true,
          collapsed: true,
          link: { type: 'generated-index' },
          items: [
            // Database Backup hub + spokes (PR 9)
            {
              type: 'category',
              label: 'Database backup',
              link: { type: 'doc', id: 'deploy-manage/maintain-upgrade/database-backup/overview' },
              items: [
                { type: 'doc', id: 'deploy-manage/maintain-upgrade/database-backup/backup-and-restore', label: 'Backup and restore' },
                { type: 'doc', id: 'deploy-manage/maintain-upgrade/database-backup/cluster-backup-and-restore', label: 'Cluster backup and restore' },
              ],
            },
            // Upgrade hub + spokes (PR 10)
            {
              type: 'category',
              label: 'Upgrade',
              link: { type: 'doc', id: 'deploy-manage/maintain-upgrade/upgrade/overview' },
              items: [
                { type: 'doc', id: 'deploy-manage/maintain-upgrade/upgrade/community', label: 'Community' },
                { type: 'doc', id: 'deploy-manage/maintain-upgrade/upgrade/enterprise', label: 'Enterprise' },
                { type: 'doc', id: 'deploy-manage/maintain-upgrade/upgrade/community-to-enterprise', label: 'Community to Enterprise' },
                { type: 'doc', id: 'deploy-manage/maintain-upgrade/upgrade/observability-stack', label: 'Observability stack' },
                { type: 'doc', id: 'deploy-manage/maintain-upgrade/upgrade/message-bus-redis', label: 'Move the message bus to Redis' },
                { type: 'doc', id: 'deploy-manage/maintain-upgrade/upgrade/cache-valkey', label: 'Move the cache to Valkey' },
                { type: 'doc', id: 'deploy-manage/maintain-upgrade/upgrade/return-to-previous-version', label: 'Return to the previous version' },
              ],
            },
          ],
        },
        // ── User Management & Security ───────────────────────────────────────
        {
          type: 'category',
          label: 'User Management & Security',
          collapsible: true,
          collapsed: true,
          link: { type: 'generated-index' },
          items: [
            // Authentication (PR 11)
            { type: 'doc', id: 'deploy-manage/user-management/authentication', label: 'Authentication' },
            // SSO hub + spokes (PR 12)
            {
              type: 'category',
              label: 'Single sign-on (SSO)',
              link: { type: 'doc', id: 'deploy-manage/user-management/sso/overview' },
              items: [
                { type: 'doc', id: 'deploy-manage/user-management/sso/configure-sso', label: 'Configure SSO' },
                { type: 'doc', id: 'deploy-manage/user-management/sso/advanced-sso', label: 'Advanced SSO configuration' },
              ],
            },
            // LDAP hub + spokes
            {
              type: 'category',
              label: 'LDAP',
              link: { type: 'doc', id: 'deploy-manage/user-management/ldap/overview' },
              items: [
                { type: 'doc', id: 'deploy-manage/user-management/ldap/configure-ldap', label: 'Configure LDAP authentication' },
                { type: 'doc', id: 'deploy-manage/user-management/ldap/advanced-ldap', label: 'Advanced LDAP configuration' },
              ],
            },
            // Permissions & Roles hub + spoke (PR 13)
            {
              type: 'category',
              label: 'Permissions & roles',
              link: { type: 'doc', id: 'deploy-manage/user-management/permissions-roles/overview' },
              items: [
                { type: 'doc', id: 'deploy-manage/user-management/permissions-roles/manage-accounts-and-permissions', label: 'Manage accounts and permissions' },
              ],
            },
            // Managing API Tokens (PR 14)
            { type: 'doc', id: 'deploy-manage/user-management/managing-api-tokens', label: 'Managing API tokens' },
            { type: 'doc', id: 'deploy-manage/user-management/managing-preferences', label: 'Managing preferences' },
          ],
        },
      ],
    },

    {
      type: 'category',
      label: 'Development Resources',
      collapsible: false,
      collapsed: false,
      link: { type: 'generated-index', slug: 'development-resources' },
      items: [
        { type: 'doc', id: 'development-resources/developer-guide', label: 'Developer Guide' },
        { type: 'doc', id: 'development-resources/sbom', label: 'Image signing and SBOM' },
        { type: 'doc', id: 'development-resources/testcontainers', label: 'Integration testing with Testcontainers' },
        {
          type: 'category',
          label: 'APIs & interfaces',
          collapsible: true,
          collapsed: true,
          items: [
            {
              type: 'category',
              label: 'GraphQL',
              link: { type: 'doc', id: 'development-resources/graphql/overview' },
              items: [
                { type: 'doc', id: 'development-resources/graphql/queries-and-mutations', label: 'Queries & mutations' },
                { type: 'doc', id: 'development-resources/graphql/stored-queries', label: 'Stored queries' },
                { type: 'doc', id: 'development-resources/graphql/single-target-queries', label: 'Single-target queries' },
                { type: 'doc', id: 'development-resources/graphql/groups', label: 'Working with groups' },
              ],
            },
            { type: 'doc', id: 'development-resources/graphql-fragments', label: 'GraphQL fragments' },
            { type: 'link', label: 'Python SDK ↗', href: 'https://docs.infrahub.app/python-sdk' },
            { type: 'link', label: 'Infrahubctl CLI ↗', href: 'https://docs.infrahub.app/infrahubctl' },
            { type: 'link', label: 'MCP Server ↗', href: 'https://docs.infrahub.app/mcp' },
          ],
        },
      ],
    },

    {
      type: 'category',
      label: 'Reference',
      collapsible: false,
      collapsed: false,
      link: {
        type: 'generated-index',
        slug: 'reference',
      },
      items: [
        {
          type: 'category',
          label: 'Schema Specification',
          link: {
            type: 'generated-index',
            slug: 'reference/schema',
          },
          items: [
            'reference/schema/node',
            'reference/schema/node-extension',
            'reference/schema/attribute',
            // { type: 'doc', id: 'topics/schema-attr-kind-number-pool', label: 'Attribute - NumberPool' },
            'reference/schema/relationship',
            'reference/schema/generic',
            'reference/schema/groups',
            'reference/schema/validator-migration',
            'reference/schema-validation',
            { type: 'doc', id: 'reference/schema-changes', label: 'Schema change fields and statuses' },
          ],
        },
        {
          type: 'category',
          label: 'CLI',
          link: {
            type: 'generated-index',
            slug: 'reference/infrahub-cli',
          },
          items: [
            'reference/infrahub-cli/infrahub-db',
            'reference/infrahub-cli/infrahub-server',
            'reference/infrahub-cli/infrahub-dev',
            'reference/infrahub-cli/infrahub-upgrade',
            'reference/infrahub-cli/infrahub-recover',
            'reference/infrahub-cli/infrahub-tasks',
          ],
        },
        {
          type: 'category',
          label: 'Configuration Files',
          link: { type: 'generated-index' },
          items: [
            { type: 'doc', id: 'reference/configuration', label: 'Infrahub Configuration' },
            { type: 'doc', id: 'reference/dotinfrahub', label: 'Repository Config' },
            { type: 'doc', id: 'reference/menu', label: 'Menu Configuration' },
            { type: 'doc', id: 'reference/infrahub-tests', label: 'Tests Configuration' },
          ],
        },
        {
          type: 'category',
          label: 'Events',
          link: { type: 'doc', id: 'reference/infrahub-events/overview' },
          items: [
            { type: 'doc', id: 'reference/infrahub-events/account', label: 'Account events' },
            { type: 'doc', id: 'reference/infrahub-events/artifact', label: 'Artifact events' },
            { type: 'doc', id: 'reference/infrahub-events/branch', label: 'Branch events' },
            { type: 'doc', id: 'reference/infrahub-events/commit', label: 'Commit events' },
            { type: 'doc', id: 'reference/infrahub-events/group', label: 'Group events' },
            { type: 'doc', id: 'reference/infrahub-events/node', label: 'Node events' },
            { type: 'doc', id: 'reference/infrahub-events/proposed', label: 'Proposed change events' },
            { type: 'doc', id: 'reference/infrahub-events/schema', label: 'Schema events' },
            { type: 'doc', id: 'reference/infrahub-events/trace', label: 'Trace events' },
            { type: 'doc', id: 'reference/infrahub-events/validator', label: 'Validator events' },
          ],
        },
        {
          type: 'category',
          label: 'Permissions',
          link: { type: 'generated-index' },
          items: [
            'reference/permissions',
          ],
        },
        {
          type: 'category',
          label: 'Authentication',
          link: { type: 'generated-index' },
          items: [
            { type: 'doc', id: 'reference/sso', label: 'SSO Reference' },
            { type: 'doc', id: 'reference/ldap', label: 'LDAP Reference' },
          ],
        },
        { type: 'doc', id: 'reference/message-bus-events', label: 'Message Bus Events' },
        { type: 'doc', id: 'reference/error-catalogue', label: 'Error Catalogue' },
        { type: 'doc', id: 'reference/metrics', label: 'Prometheus Metrics' },
        { type: 'doc', id: 'reference/graph-traversal', label: 'Graph Traversal' },
      ],
    },

    {
      type: 'category',
      label: 'Project',
      collapsible: false,
      collapsed: false,
      items: [
        {
          type: 'category',
          label: 'Contributing',
          collapsible: true,
          collapsed: true,
          link: {
            type: 'generated-index',
            slug: 'development',
          },
          items: [
            'development/git-best-practices',
            'development/editor',
            'development/changelog',
            'development/backend',
            {
              type: 'category',
              label: 'Frontend guide',
              link: { type: 'doc', id: 'development/frontend/readme' },
              items: [
                'development/frontend/getting-set-up',
                'development/frontend/testing-guidelines',
              ],
            },
            { type: 'doc', id: 'development-resources/local-demo-environment', label: 'Local Demo Environment' },
            'development/docs',
            'development/style-guide',
          ],
        },
        {
          type: 'category',
          label: 'Release Notes',
          collapsible: true,
          collapsed: true,
          link: {
            type: 'generated-index',
            slug: 'release-notes',
          },
          items: [
            {
              type: 'category',
              label: 'Infrahub',
              link: { type: 'doc', id: 'release-notes/infrahub/index' },
              items: [
                ...generateInfrahubReleaseSidebar(),
                { type: 'doc', id: 'release-notes/infrahub/docs-restructure', label: 'Documentation restructure' },
              ],
            },
            {
              type: 'category',
              label: 'Deprecation Guides',
              link: {
                type: 'generated-index',
                slug: 'release-notes/deprecation-guides',
              },
              items: [
                'release-notes/deprecation-guides/display_labels',
                'release-notes/deprecation-guides/number-pool-ranges',
                'release-notes/deprecation-guides/restricted-namespace-extensions',
                'release-notes/deprecation-guides/schema-load-write-contract',
                'release-notes/deprecation-guides/sso-account-name-fallback',
                'release-notes/deprecation-guides/task-history-retention',
                'release-notes/deprecation-guides/task-manager-settings',
              ],
            },
          ],
        },
      ],
    },
  ],
};

export default sidebars;
