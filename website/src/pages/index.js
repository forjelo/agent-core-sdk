import React from 'react';
import Layout from '@theme/Layout';
import Link from '@docusaurus/Link';

export default function Home() {
  return (
    <Layout
      title="Agent Core SDK"
      description="Composable core for project-scoped AI agents"
    >
      <main style={{maxWidth: '900px', margin: '0 auto', padding: '5rem 2rem'}}>
        <h1>Agent Core SDK</h1>

        <p>
          A composable, project-scoped runtime for building and operating AI agents.
        </p>

        <p>
          <Link className="button button--primary button--lg" to="/guides/quickstart">
            Get Started
          </Link>
        </p>
      </main>
    </Layout>
  );
}
