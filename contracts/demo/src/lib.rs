#![no_std]

//! Minimal upgradeable demo target for the Soroban Upgrade Watchtower.
//!
//! v1 (default features): `version()` returns 1.
//! v2 (`--features v2`):  `version()` returns 2, so the Wasm hash differs.
//! The admin can swap the contract's executable in place with `upgrade`,
//! which is exactly the event the watcher must detect and attest.

use soroban_sdk::{contract, contractimpl, contracttype, Address, BytesN, Env};

#[contracttype]
#[derive(Clone)]
pub enum DataKey {
    Admin,
}

#[contract]
pub struct Demo;

#[contractimpl]
impl Demo {
    pub fn __constructor(env: Env, admin: Address) {
        env.storage().instance().set(&DataKey::Admin, &admin);
    }

    pub fn version(_env: Env) -> u32 {
        if cfg!(feature = "v2") {
            2
        } else {
            1
        }
    }

    pub fn admin(env: Env) -> Address {
        env.storage().instance().get(&DataKey::Admin).unwrap()
    }

    /// Admin-only in-place upgrade to an already-uploaded Wasm hash.
    pub fn upgrade(env: Env, new_wasm_hash: BytesN<32>) {
        let admin: Address = env.storage().instance().get(&DataKey::Admin).unwrap();
        admin.require_auth();
        env.deployer().update_current_contract_wasm(new_wasm_hash);
    }
}

#[cfg(test)]
mod test {
    use super::*;
    use soroban_sdk::testutils::Address as _;

    #[test]
    fn version_and_admin() {
        let env = Env::default();
        env.mock_all_auths();
        let admin = Address::generate(&env);
        let id = env.register(Demo, (admin.clone(),));
        let client = DemoClient::new(&env, &id);
        assert_eq!(client.admin(), admin);
        #[cfg(not(feature = "v2"))]
        assert_eq!(client.version(), 1);
        #[cfg(feature = "v2")]
        assert_eq!(client.version(), 2);
    }
}
