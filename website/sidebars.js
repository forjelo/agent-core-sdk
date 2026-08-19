module.exports = {
  docsSidebar: [
    'intro',
    {
      type: 'category',
      label: 'Start here',
      collapsed: false,
      items: [
        'guides/quickstart',
        'guides/dx',
        'guides/cli',
      ],
    },
    {
      type: 'category',
      label: 'Compose agents',
      collapsed: false,
      items: [
        'agents',
        'prompts-skills-mcp',
        'guides/memory-rag',
        'guides/router',
        'guides/browser',
        'guides/subagents',
        'guides/background-tasks',
      ],
    },
    {
      type: 'category',
      label: 'Operate',
      collapsed: false,
      items: [
        'guides/control-mcp',
        'guides/calibration',
        'open-webui',
        'guides/vault',
      ],
    },
    {
      type: 'category',
      label: 'Architecture',
      collapsed: false,
      items: [
        'concepts/architecture',
        'runtime-contract',
      ],
    },
    {
      type: 'category',
      label: 'Reference',
      collapsed: true,
      items: [
        'reference/python-api',
        'guides/publishing',
      ],
    },
  ],
};
