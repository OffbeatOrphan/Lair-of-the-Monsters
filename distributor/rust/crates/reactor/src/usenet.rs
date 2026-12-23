//! The one way to Usenet: one client for every Biome and provider, and a [`Lane`] on every call.

use std::sync::Arc;

use infinidysk_nntp::{Body, Client, Demand, Error, Expect, Workload};

use crate::repair_hook::{self, RepairLookup};
use crate::types::Lane;

#[derive(Clone)]
pub struct Usenet(Arc<Client>);

impl Usenet {
    pub fn new(repairs: Arc<dyn RepairLookup>) -> Self {
        let client = Client::new([]);
        client.set_repairs(repair_hook::for_client(repairs));
        Self(Arc::new(client))
    }

    /// For a `SegmentReader`, which names the lane of each article it reads by itself.
    #[must_use]
    pub const fn client(&self) -> &Arc<Client> {
        &self.0
    }

    /// An article's decoded bytes, a repaired one's first.
    pub async fn body(&self, lane: Lane, id: &str, expect: Option<Expect>) -> Result<Body, Error> {
        let demand = match lane {
            Lane::Background => {
                return self
                    .0
                    .body_with(id, Workload::Queue, None, None, expect)
                    .await;
            }
            Lane::Blocking => Demand::blocking(),
            Lane::ReadAhead => Demand::read_ahead(),
        };
        if let Ok(Some(body)) = self.0.repaired(id, expect).await {
            return Ok(body);
        }
        self.0
            .provider_stream_body(id, None, None, expect, &demand)
            .await
    }

    /// Whether the article is there.
    pub async fn stat(&self, lane: Lane, id: &str) -> Result<(), Error> {
        let workload = match lane {
            Lane::Blocking => Workload::Stream,
            Lane::ReadAhead => Workload::Queue,
            Lane::Background => Workload::Health,
        };
        self.0.stat(id, workload, None).await
    }
}
