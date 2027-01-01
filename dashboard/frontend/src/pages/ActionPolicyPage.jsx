import PageHeader from '../components/common/PageHeader'
import PolicyCard from '../components/PolicyCard'

// Mirrors policies/remediation.rego and policies/protected.json.
// If you change a rule or a number there, change it here too.
// The executor also re-checks the policy right before it runs an action.
const GLOBAL_RULES = {
  icon: 'Shield',
  title: 'Applies to every action',
  description: 'These checks run before any action, whatever the AI proposes.',
  guardrails: [
    'Only the warden-demo namespace is allowed',
    'kube-system, monitoring, warden-system and other system namespaces are protected',
    'Requests missing the action, namespace or target are denied',
    'Any action not on this list is denied',
    'Fails closed: if the policy engine is unreachable, nothing runs',
    'Every approved action is checked again by the executor right before it runs',
  ],
  enabled: true,
  badge: 'Always on',
}

const POLICIES = [
  {
    icon: 'RotateCcw',
    title: 'Restart Deployment or Pod',
    description:
      'Rolls the pods of a Deployment, or deletes one pod so the Deployment recreates it.',
    guardrails: [
      'Low risk only when the AI confidence is at least 70%, otherwise a human must approve',
      'The executor saves a snapshot, checks health on live metrics and restores it if the fix fails',
    ],
    enabled: true,
  },
  {
    icon: 'Monitor',
    title: 'Scale Deployment',
    description: 'Changes the replica count of a Deployment.',
    guardrails: [
      'Never below the minimum (2 for checkoutservice and frontend, 1 for others)',
      'Never above 5 replicas',
      'Scale-ups of up to 2 replicas are low risk; scale-downs and bigger jumps need approval',
    ],
    enabled: true,
  },
  {
    icon: 'Flag',
    title: 'Escalate to a Human',
    description:
      'The AI hands the incident to a person when it cannot fix it safely, for example a missing image.',
    guardrails: [
      'Changes nothing in the cluster',
      'Always allowed, because it only notifies',
    ],
    enabled: true,
  },
  {
    icon: 'RotateCcw',
    title: 'Rollback Deployment',
    description:
      'Reverts to a previous Deployment revision when a recent release correlates with the incident.',
    guardrails: [
      'Policy is ready: always high risk, always needs human approval',
      'The executor cannot run it yet',
    ],
    enabled: false,
  },
  {
    icon: 'Flag',
    title: 'Toggle Feature Flag',
    description:
      'Switches a feature flag off or on when a flagged feature correlates with the incident.',
    guardrails: ['Not supported yet: the policy denies it as an unknown action'],
    enabled: false,
  },
]

function ActionPolicyPage() {
  return (
    <div>
      <PageHeader
        title="Action Policy"
        subtitle="What Warden may do, as enforced by the policy engine. Today every action still waits for a human approval."
      />
      <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
        <div className="md:col-span-2">
          <PolicyCard {...GLOBAL_RULES} />
        </div>
        {POLICIES.map((policy) => (
          <PolicyCard key={policy.title} {...policy} />
        ))}
      </div>
    </div>
  )
}

export default ActionPolicyPage