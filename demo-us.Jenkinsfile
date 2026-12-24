@Library('jenkins-library@master') _

// demo-us: plane demo on EKS `shipsy-demo-us-eks` (account 422575429796, us-west-2). It runs next to demo.Jenkinsfile
// (ECS demo-plane-*, config from Vault), which stays live until the final demo cutover.
//
// Config: no Vault. Only the API image (apiserver, celery, celery-beat) has config: the pod's render-config init container
// renders it from Secrets Manager over /code/plane/file.env (shipsy-deployments accounts/shipsy-demo-us/plane-apiserver,
// plane-celery, plane-celery-beat). The Dockerfile still COPYs $ENV_FILE_PATH, so the build gets a placeholder.
//   demo/service/plane/app_secrets
// The web and admin images have no config at all: demo.Jenkinsfile passes them no build args, so their NEXT_PUBLIC_* values
// are the Dockerfile defaults (same host, /god-mode, /spaces) and there is nothing to read at build time.
//
// COMMIT: the commit to build. EKS must run the same code as ECS, so give the commit of the running ECS image
// (24 Dec 2026: e5f3a0624f3da36c122c164b4bc36e7e9611af2d).
// Image: 422575429796.dkr.ecr.us-west-2.amazonaws.com/plane-{frontend,adminpanel,apiserver}:demo-us-<commit7>-b<build>; no sandbox tag can match it.
// Runs on jenkins-sandbox-node (EC2 in 422575429796), whose instance role pushes to that registry: no AWS key here.

def projectEnv = "demo"
def demoUsRegistry = "422575429796.dkr.ecr.us-west-2.amazonaws.com"
def buildContext = "demo-us-build-context"
def configStoragePath = "config-files"
// ECR repository: build context folder, Dockerfile, the deployments that run the image
def images = [
    "plane-frontend"  : [context: ".", dockerfile: "web/Dockerfile.web", deployments: ["plane-frontend"]],
    "plane-adminpanel": [context: ".", dockerfile: "admin/Dockerfile.admin", deployments: ["plane-admin-panel"]],
    "plane-apiserver" : [context: "apiserver", dockerfile: "apiserver/Dockerfile.api", deployments: ["plane-apiserver", "plane-celery", "plane-celery-beat"]],
]
def imageTag // set by Prepare source

pipeline {
    agent { label 'jenkins-sandbox-node' }
    // Two runs could merge their manifest PRs out of order and roll EKS back to the older image.
    options { disableConcurrentBuilds() }
    parameters {
        string(name: 'COMMIT', defaultValue: '', description: 'Commit SHA to build (the one the ECS demo image runs). Required.')
    }
    stages {
        stage ("Send Build started message") {
            steps {
                sendSlackMessage (
                    messageType: "start",
                    slackEnvironment: "${projectEnv}"
                )
            }
        }

        stage ("Prepare source") {
            steps {
                script {
                    def commit = (params.COMMIT ?: '').trim()
                    if (!(commit ==~ /[0-9a-f]{7,40}/)) { error("COMMIT is required: a commit SHA of 7 to 40 characters") }
                    def sha = sh(script: "git rev-parse --verify '${commit}^{commit}'", returnStdout: true).trim()
                    sh "rm -rf ${buildContext} && mkdir -p ${buildContext} && git archive ${sha} | tar -x -C ${buildContext}"
                    writeFile file: "${buildContext}/apiserver/${configStoragePath}/.env", text: "# placeholder: the pod gets the real values from Secrets Manager\n"
                    imageTag = "demo-us-${sha.take(7)}-b${env.BUILD_NUMBER}".toString()
                    echo "Images: ${images.keySet().join(', ')} with tag ${imageTag}"
                }
            }
        }

        stage ("Build docker image") {
            steps {
                script {
                    if (!imageTag) { error("image name is empty: restarting from a later stage is not supported, run the whole pipeline") }
                    for (String repository : images.keySet()) {
                        def args = repository == "plane-apiserver" ? "--build-arg ENV_FILE_PATH=${configStoragePath}/.env " : ""
                        sh "docker build ${args}-f ${buildContext}/${images[repository].dockerfile} -t ${demoUsRegistry}/${repository}:${imageTag} ${buildContext}/${images[repository].context}"
                    }
                }
            }
        }

        stage ("Push image to demo-us ECR") {
            steps {
                script {
                    if (!imageTag) { error("image name is empty: run the whole pipeline") }
                    // A throwaway Docker config: the ECR login never outlives this build on the shared agent.
                    def dockerConfig = "${env.WORKSPACE_TMP ?: env.WORKSPACE}/demo-us-docker-config"
                    def dockerHost = sh(script: "docker context inspect --format '{{.Endpoints.docker.Host}}'", returnStdout: true).trim()
                    withEnv(["DOCKER_CONFIG=${dockerConfig}", "DOCKER_HOST=${dockerHost}"]) {
                        try {
                            sh "set +x; mkdir -p \"\$DOCKER_CONFIG\" && aws ecr get-login-password --region us-west-2 | docker login --username AWS --password-stdin ${demoUsRegistry}"
                            for (String repository : images.keySet()) {
                                sh "docker push ${demoUsRegistry}/${repository}:${imageTag}"
                            }
                        } finally {
                            sh 'rm -rf -- "$DOCKER_CONFIG"'
                        }
                    }
                }
            }
        }

        stage ("ArgoCD commit") {
            steps {
                script {
                    if (!imageTag) { error("image name is empty: run the whole pipeline") }
                    for (String repository : images.keySet()) {
                        for (String app : images[repository].deployments) {
                            argocdCommit(
                                dockerImageUri    : "${demoUsRegistry}/${repository}:${imageTag}".toString(),
                                deploymentYamlPath: "accounts/shipsy-demo-us/${app}/deployment.yaml".toString(),
                                // Only the app container: the render-config init container keeps its own image.
                                containerName     : app,
                                credentialsId     : "shipsy-tech-user",
                                autoMerge         : true
                            )
                        }
                    }
                }
            }
        }
    }
    post {
        always {
            script {
                if (imageTag) {
                    for (String repository : images.keySet()) { sh "docker rmi ${demoUsRegistry}/${repository}:${imageTag} || true" }
                }
            }
            sendSlackMessage (
                messageType: "post",
                slackEnvironment: "${projectEnv}"
            )
        }
        cleanup {
            deleteDir()
        }
    }
}
