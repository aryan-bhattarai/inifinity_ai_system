import grpc from 'k6/net/grpc';
import { check, sleep } from 'k6';
import { Trend, Counter, Rate } from 'k6/metrics';

// Custom Metrics
const scanInputDuration = new Trend('scan_input_duration', true);
const scanOutputDuration = new Trend('scan_output_duration', true);
const healthDuration = new Trend('health_duration', true);
const threatBlockedRate = new Rate('threats_blocked_rate');
const scanSuccessRate = new Rate('scan_success_rate');
const errorCount = new Counter('grpc_error_count');

// Load Proto Definition
const client = new grpc.Client();
client.load(['../../proto'], 'analytics_guard.proto');

// Load Test Payloads
const testData = JSON.parse(open('./payloads.json'));

const TARGET_HOST = __ENV.GRPC_HOST || '10.3.5.12:50051';
const AUTH_TOKEN = __ENV.GRPC_TOKEN; // required: never hardcode the guard token
if (!AUTH_TOKEN) {
  throw new Error('Set GRPC_TOKEN (the LLM_GUARD_GRPC_TOKEN value) when running this test.');
}
const TEST_PROFILE = __ENV.PROFILE || 'load'; // 'smoke', 'load', 'stress', 'soak'

// Define Execution Profiles
const profiles = {
  // 1. Smoke test: 1 VU for sanity check
  smoke: {
    vus: 1,
    duration: '10s',
  },

  // 2. Load test: Ramp up to 15 VUs, sustain, ramp down
  load: {
    stages: [
      { duration: '15s', target: 5 },   // Warm up
      { duration: '30s', target: 15 },  // Moderate load
      { duration: '30s', target: 25 },  // Peak expected concurrent load
      { duration: '15s', target: 0 },   // Cool down
    ],
  },

  // 3. Stress test: Push to high concurrency to find limits and latency degradation
  stress: {
    stages: [
      { duration: '15s', target: 10 },
      { duration: '30s', target: 30 },
      { duration: '30s', target: 50 },
      { duration: '30s', target: 70 },
      { duration: '15s', target: 0 },
    ],
  },

  // 4. Concurrency Step test: Fixed step stages to measure latency per concurrency level
  concurrency_step: {
    stages: [
      { duration: '20s', target: 1 },
      { duration: '20s', target: 5 },
      { duration: '20s', target: 10 },
      { duration: '20s', target: 20 },
      { duration: '20s', target: 30 },
      { duration: '10s', target: 0 },
    ],
  },

  // 5. Fixed tier benchmark: constant VUs for a fixed duration
  fixed: {
    vus: parseInt(__ENV.VUS || '1', 10),
    duration: __ENV.DURATION || '25s',
  },
};

export const options = {
  ...profiles[TEST_PROFILE] || profiles.load,
  summaryTrendStats: ['avg', 'min', 'med', 'max', 'p(90)', 'p(95)', 'p(99)'],
  thresholds: {
    'grpc_req_duration': ['p(95)<5000'],
    'scan_success_rate': ['rate>0.90'],
  },
};

let isConnected = false;

export default function () {
  if (!isConnected) {
    try {
      client.connect(TARGET_HOST, {
        plaintext: false,
        timeout: '10s',
      });
      isConnected = true;
    } catch (err) {
      errorCount.add(1);
      scanSuccessRate.add(0);
      sleep(1);
      return;
    }
  }

  const metadata = {
    authorization: `Bearer ${AUTH_TOKEN}`,
  };

  const rand = Math.random();

  // 70% ScanInput, 20% ScanOutput, 10% Health probe
  if (rand < 0.70) {
    // 80% Clean user prompts, 20% adversarial injection attempts
    const isAttack = Math.random() < 0.20;
    const pool = isAttack ? testData.attack_inputs : testData.clean_inputs;
    const query = pool[Math.floor(Math.random() * pool.length)];

    const payload = {
      user_query: query,
      request_id: `k6-${__VU}-${__ITER}-${Date.now()}`,
    };

    const start = Date.now();
    let res;
    try {
      res = client.invoke('analytics_guard.AnalyticsGuard/ScanInput', payload, {
        metadata: metadata,
        timeout: '15s',
      });
    } catch (e) {
      isConnected = false;
    }
    scanInputDuration.add(Date.now() - start);

    const ok = check(res, {
      'ScanInput status OK': (r) => r && r.status === grpc.StatusOK,
    });

    if (ok && res.message) {
      scanSuccessRate.add(1);
      if (isAttack) {
        // Attack should be blocked
        threatBlockedRate.add(res.message.allowed === false ? 1 : 0);
      } else {
        // Clean input should be allowed
        threatBlockedRate.add(0);
      }
    } else {
      scanSuccessRate.add(0);
      errorCount.add(1);
      if (!res || res.status !== grpc.StatusOK) {
        isConnected = false;
      }
    }

  } else if (rand < 0.90) {
    // ScanOutput
    const sample = testData.outputs[Math.floor(Math.random() * testData.outputs.length)];
    const payload = {
      user_query: sample.query,
      model_output: sample.output,
      request_id: `k6-out-${__VU}-${__ITER}-${Date.now()}`,
    };

    const start = Date.now();
    let res;
    try {
      res = client.invoke('analytics_guard.AnalyticsGuard/ScanOutput', payload, {
        metadata: metadata,
        timeout: '15s',
      });
    } catch (e) {
      isConnected = false;
    }
    scanOutputDuration.add(Date.now() - start);

    const ok = check(res, {
      'ScanOutput status OK': (r) => r && r.status === grpc.StatusOK,
    });

    if (ok) {
      scanSuccessRate.add(1);
    } else {
      scanSuccessRate.add(0);
      errorCount.add(1);
      if (!res || res.status !== grpc.StatusOK) {
        isConnected = false;
      }
    }

  } else {
    // Health check probe
    const start = Date.now();
    let res;
    try {
      res = client.invoke('analytics_guard.AnalyticsGuard/Health', {}, {
        metadata: metadata,
        timeout: '5s',
      });
    } catch (e) {
      isConnected = false;
    }
    healthDuration.add(Date.now() - start);

    const ok = check(res, {
      'Health status OK': (r) => r && r.status === grpc.StatusOK,
    });

    if (ok) {
      scanSuccessRate.add(1);
    } else {
      scanSuccessRate.add(0);
      errorCount.add(1);
      if (!res || res.status !== grpc.StatusOK) {
        isConnected = false;
      }
    }
  }

  // Pacing: slight sleep between user requests to simulate human/agent cadence
  sleep(0.05 + Math.random() * 0.1);
}

