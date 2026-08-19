const path = require('path');
const {themes: prismThemes} = require('prism-react-renderer');

const repository = process.env.GITHUB_REPOSITORY || '';
const [owner, repo] = repository.includes('/') ? repository.split('/') : ['', ''];
const runningOnPages = Boolean(process.env.GITHUB_ACTIONS && owner && repo);

const url = process.env.DOCS_URL || (runningOnPages
  ? `https://${owner}.github.io`
  : 'http://localhost:3000');
const baseUrl = process.env.DOCS_BASE_URL || (runningOnPages ? `/${repo}/` : '/');

module.exports = {
  title: 'Agent Core SDK',
  tagline: 'Build agents. Keep the core composable.',
  favicon: 'img/agentcore-mark.svg',
  url,
  baseUrl,
  onBrokenLinks: 'throw',
  onBrokenMarkdownLinks: 'warn',
  organizationName: owner || 'forjelo',
  projectName: repo || 'agent-core-sdk',
  trailingSlash: false,
  presets: [
    [
      'classic',
      {
        docs: {
          path: path.resolve(__dirname, '../docs'),
          routeBasePath: '/',
          sidebarPath: require.resolve('./sidebars.js'),
          showLastUpdateAuthor: true,
          showLastUpdateTime: true,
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
    image: 'img/social-card.svg',
    metadata: [
      {name: 'theme-color', content: '#0b0c10'},
      {name: 'keywords', content: 'agents, AI agents, MCP, RAG, memory, agent runtime, Forjelo'},
    ],
    colorMode: {
      defaultMode: 'dark',
      disableSwitch: false,
      respectPrefersColorScheme: true,
    },
    navbar: {
      title: 'AgentCore',
      hideOnScroll: true,
      logo: {
        alt: 'AgentCore',
        src: 'img/agentcore-mark.svg',
      },
      items: [
        {to: '/guides/quickstart', label: 'Quickstart', position: 'left'},
        {to: '/concepts/architecture', label: 'Architecture', position: 'left'},
        {to: '/guides/control-mcp', label: 'Control Plane', position: 'left'},
        {to: '/runtime-contract', label: 'Runtime', position: 'left'},
        {to: '/open-webui', label: 'Open WebUI', position: 'left'},
        {to: '/reference/python-api', label: 'API', position: 'right'},
        ...(repository
          ? [{href: `https://github.com/${repository}`, label: 'GitHub ↗', position: 'right'}]
          : [{href: 'https://github.com/forjelo/agent-core-sdk', label: 'GitHub ↗', position: 'right'}]),
      ],
    },
    footer: {
      style: 'dark',
      links: [
        {
          title: 'Build',
          items: [
            {label: 'Quickstart', to: '/guides/quickstart'},
            {label: 'Named agents', to: '/agents'},
            {label: 'Prompts & skills', to: '/prompts-skills-mcp'},
          ],
        },
        {
          title: 'Runtime',
          items: [
            {label: 'Architecture', to: '/concepts/architecture'},
            {label: 'Memory + RAG', to: '/guides/memory-rag'},
            {label: 'Router', to: '/guides/router'},
            {label: 'Runtime contract', to: '/runtime-contract'},
          ],
        },
        {
          title: 'Operate',
          items: [
            {label: 'Control MCP', to: '/guides/control-mcp'},
            {label: 'Calibration', to: '/guides/calibration'},
            {label: 'Open WebUI', to: '/open-webui'},
            {label: 'Vault', to: '/guides/vault'},
          ],
        },
        {
          title: 'Project',
          items: [
            {label: 'GitHub', href: repository ? `https://github.com/${repository}` : 'https://github.com/forjelo/agent-core-sdk'},
            {label: 'Contributing', href: repository ? `https://github.com/${repository}/blob/main/CONTRIBUTING.md` : 'https://github.com/forjelo/agent-core-sdk/blob/main/CONTRIBUTING.md'},
            {label: 'Security', href: repository ? `https://github.com/${repository}/blob/main/SECURITY.md` : 'https://github.com/forjelo/agent-core-sdk/blob/main/SECURITY.md'},
          ],
        },
      ],
      copyright: `Agent Core SDK · Apache-2.0 · ${new Date().getFullYear()}`,
    },
    prism: {
      theme: prismThemes.github,
      darkTheme: prismThemes.dracula,
      additionalLanguages: ['bash', 'python', 'json', 'yaml', 'toml'],
    },
  },
};
