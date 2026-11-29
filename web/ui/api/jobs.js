// Long work the server runs as a job (requirements S13.8.7): answered 202 with the job, which is
// asked after until it is done or failed.
import { api } from './client.js';

/**
 * Wait for a job to finish, asked again quickly at first, then each second.
 * @param {string} id
 * @param {string} late what to say when it takes too long: it carries on regardless
 */
export async function finished(id, late) {
  for (let i = 0; i < 600; i++) {
    const job = await api.get(`/jobs/${id}`);
    if (job.state === 'done' || job.state === 'failed') return job;
    await new Promise((r) => setTimeout(r, i < 10 ? 200 : 1000));
  }
  throw new Error(late);
}
