import React from 'react';
import clsx from 'clsx';
import Link from '@docusaurus/Link';
import Layout from '@theme/Layout';
import styles from './index.module.css';

const capabilities = [
  ['Sessions', 'Durable project-scoped sessions with isolated chat history.', '/agents'],
  ['Memory + RAG', 'SQLite WAL memory, FAISS retrieval and directed RagGraph context.', '/guides/memory-rag'],
  ['Router', 'Responsibility-based routing across research, runtime and architecture models.', '/guides/router'],
  ['Control MCP', 'Inspect, propose, evaluate, approve, commit and roll back calibrations.', '/guides/control-mcp'],
  ['Vault', 'SecretRef boundaries with encrypted local storage and non-exportable values.', '/guides/vault'],
  ['Runtime', 'Stateful core plus remote stateless executors with local fallback.', '/runtime-contract'],
];

const flow = [
  ['01', 'Describe intent', 'Talk to an agent from Open WebUI, CLI or any compatible client.'],
  ['02', 'Compose context', 'AgentCore assembles prompt, skills, memory, RAG and graph context.'],
  ['03', 'Route work', 'The router sends each responsibility to the configured provider or executor.'],
  ['04', 'Persist + calibrate', 'Sessions stay durable while the Control MCP keeps changes auditable and reversible.'],
];

function CapabilityCard({title, body, to}) {
  return (
    <Link className={styles.card} to={to}>
      <div className={styles.cardTop}>
        <span className={styles.cardDot} />
        <span className={styles.cardArrow}>↗</span>
      </div>
      <h3>{title}</h3>
      <p>{body}</p>
    </Link>
  );
}

export default function Home() {
  return (
    <Layout
      title="Composable runtime for AI agents"
      description="AgentCore is a project-scoped runtime for durable, calibratable AI agents."
    >
      <main className={styles.page}>
        <section className={styles.hero}>
          <div className={styles.heroGlow} />
          <div className={styles.heroCopy}>
            <div className={styles.eyebrowRow}>
              <span className={styles.badge}>Agent Core SDK</span>
              <span className={styles.status}><i /> v0.9.3</span>
            </div>
            <h1>Build agents.<br/><span>Keep the core composable.</span></h1>
            <p className={styles.lead}>
              A project-scoped runtime for durable sessions, retrieval, model routing,
              tools, browser automation, remote execution and human-governed calibration.
            </p>
            <div className={styles.actions}>
              <Link className="button button--primary button--lg" to="/guides/quickstart">Start building</Link>
              <Link className={styles.secondaryAction} to="/concepts/architecture">Explore architecture <span>→</span></Link>
            </div>
            <div className={styles.miniMeta}>
              <span>Apache-2.0</span><span>Python</span><span>MCP</span><span>OpenAI-compatible</span>
            </div>
          </div>

          <div className={styles.heroPanel} aria-label="AgentCore runtime flow">
            <div className={styles.windowBar}>
              <div><i/><i/><i/></div>
              <span>agentcore / runtime</span>
            </div>
            <div className={styles.runtimeMap}>
              <div className={styles.nodeLarge}>
                <span className={styles.nodeLabel}>CLIENTS</span>
                <strong>Open WebUI · CLI · MCP</strong>
              </div>
              <div className={styles.connector}>↓</div>
              <div className={styles.nodeAccent}>
                <span className={styles.nodeLabel}>AGENTCORE</span>
                <strong>Gateway + Kernel</strong>
                <small>sessions · memory · RAG · skills</small>
              </div>
              <div className={styles.splitConnector}><span>↙</span><span>↓</span><span>↘</span></div>
              <div className={styles.nodeGrid}>
                <div><span>ROUTER</span><strong>Models</strong></div>
                <div><span>CONTROL</span><strong>MCP</strong></div>
                <div><span>EXECUTOR</span><strong>Remote</strong></div>
              </div>
            </div>
          </div>
        </section>

        <section className={styles.section}>
          <div className={styles.sectionHead}>
            <div>
              <span className={styles.kicker}>CORE SURFACES</span>
              <h2>One runtime, explicit boundaries.</h2>
            </div>
            <p>Specialists live outside the SDK. AgentCore owns the primitives they compose.</p>
          </div>
          <div className={styles.cardGrid}>
            {capabilities.map(([title, body, to]) => <CapabilityCard key={title} title={title} body={body} to={to} />)}
          </div>
        </section>

        <section className={clsx(styles.section, styles.workflowSection)}>
          <div className={styles.sectionHead}>
            <div>
              <span className={styles.kicker}>RUNTIME FLOW</span>
              <h2>From intent to durable execution.</h2>
            </div>
            <Link className={styles.textLink} to="/runtime-contract">Read runtime contract →</Link>
          </div>
          <div className={styles.flowGrid}>
            {flow.map(([num, title, body]) => (
              <div className={styles.flowItem} key={num}>
                <span>{num}</span>
                <h3>{title}</h3>
                <p>{body}</p>
              </div>
            ))}
          </div>
        </section>

        <section className={styles.consoleSection}>
          <div className={styles.consoleCopy}>
            <span className={styles.kicker}>VISUAL OPERATIONS</span>
            <h2>Operate from a chat, not a maze of config files.</h2>
            <p>Expose agents as OpenAI-compatible models in Open WebUI, then use the Control MCP to inspect and calibrate them conversationally.</p>
            <div className={styles.actions}>
              <Link className="button button--secondary" to="/open-webui">Open WebUI guide</Link>
              <Link className={styles.secondaryAction} to="/guides/control-mcp">Control MCP <span>→</span></Link>
            </div>
          </div>
          <div className={styles.chatMock}>
            <div className={styles.chatTop}><span>software-engineer</span><b>online</b></div>
            <div className={styles.messageUser}>Calibra o RAG desse agente. Está puxando contexto demais.</div>
            <div className={styles.messageAgent}>
              <span>AgentCore</span>
              <p>Proponho reduzir <code>rag.top_k</code> de 20 para 8 e <code>graph_depth</code> de 4 para 2.</p>
              <div className={styles.proposal}><b>−54%</b><small>estimated context size</small></div>
              <button type="button">Review proposal</button>
            </div>
          </div>
        </section>

        <section className={styles.cta}>
          <div>
            <span className={styles.kicker}>GET STARTED</span>
            <h2>Your first durable agent is a few commands away.</h2>
          </div>
          <Link className="button button--primary button--lg" to="/guides/quickstart">Quickstart →</Link>
        </section>
      </main>
    </Layout>
  );
}
