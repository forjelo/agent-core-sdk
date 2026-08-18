const path = require('path');

const repository = process.env.GITHUB_REPOSITORY || '';
const [owner, repo] = repository.includes('/') ? repository.split('/') : ['', ''];
const runningOnPages = Boolean(process.env.GITHUB_ACTIONS && owner && repo);

const url = process.env.DOCS_URL || (runningOnPages
  ? `https://${owner}.github.io`
  : 'http://localhost:3000');
const baseUrl = process.env.DOCS_BASE_URL || (runningOnPages ? `/${repo}/` : '/');

module.exports = {
  title: 'Agent Core SDK',
  tagline: 'A composable core for project-scoped AI agents',
  url,
  baseUrl,
  onBrokenLinks: 'throw',
  onBrokenMarkdownLinks: 'warn',
  organizationName: owner || undefined,
  projectName: repo || undefined,
  presets: [
    [
      'classic',
      {
        docs: {
          path: path.resolve(__dirname, '../docs'),
          routeBasePath: '/',
          sidebarPath: require.resolve('./sidebars.js'),
          editUrl: repository
            ? `https://github.com/${repository}/edit/main/docs/`
            : undefined,
        },
        blog: false,
        theme: {
          customCss: require.resolve('./src/css/custom.css'),
        },
      },
    ],
  ],
  themeConfig: {
    navbar: {
      title: 'Agent Core SDK',
      items: [
        {to: '/guides/quickstart', label: 'Guides', position: 'left'},
        {to: '/reference/python-api', label: 'API', position: 'left'},
        ...(repository
          ? [{href: `https://github.com/${repository}`, label: 'GitHub', position: 'right'}]
          : []),
      ],
    },
    footer: {
      style: 'dark',
      links: [
        {
          title: 'Docs',
          items: [
            {label: 'Quickstart', to: '/guides/quickstart'},
            {label: 'Architecture', to: '/concepts/architecture'},
          ],
        },
        {
          title: 'Project',
          items: [
            {label: 'Contributing', href: repository ? `https://github.com/${repository}/blob/main/CONTRIBUTING.md` : '#'},
            {label: 'Security', href: repository ? `https://github.com/${repository}/blob/main/SECURITY.md` : '#'},
          ],
        },
      ],
      copyright: `Copyright © ${new Date().getFullYear()} Agent Core SDK contributors. Apache-2.0.`,
    },
    prism: {
      additionalLanguages: ['bash', 'python'],
    },
  },
};
