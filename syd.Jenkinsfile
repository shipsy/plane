@Library('jenkins-library@master') _

// Sydney runs on EKS only (shipsy-deployments accounts/shipsy-syd/plane-*); the five ECS services are at desired 0
// and are no longer deployed. Config: no Vault. The apiserver, celery and celery-beat pods' render-config init
// container renders file.env from Secrets Manager and mounts it over /code/plane/file.env, so the API image only gets
// a placeholder here (apiserver/Dockerfile.api is shared with the other regions and still COPYs ENV_FILE_PATH).

// Project Level Configurations
def repository = "plane"
def projectEnv = "prod"

def configStoragePath = "config-files"

// Docker Based Configurations
def awsRegion = "ap-southeast-2"
def dockerBuildLevelArguments = [
    ENV_FILE_PATH: "${configStoragePath}/.env"
]

// Image names = syd ECR repo names (one image per repo).
// The apiserver code image is pushed to 3 repos (apiserver, celery, beat)
// because on syd each of those services deploys from its own repo.
// Tags are "prod-<sha><cfgver>" (generateDockerImageName) — unique per build.
def credentialsId = "ext_jenkins_login_user_vault"
def webImageNamePrefix    = "prod-plane-frontend-syd-ecr"
def adminImageNamePrefix  = "prod-plane-admin-panel-syd-ecr"
def apiImageNamePrefix    = "prod-plane-apiserver-syd-ecr"
def celeryImageNamePrefix = "plane-apiserver-celery-syd-ecr"
def beatImageNamePrefix   = "prod-plane-celery-beat-syd-ecr"
def webImageName
def adminImageName
def apiImageName
def celeryImageName
def beatImageName

pipeline {
    agent { label 'jenkins-sydney-node' }

    stages {
        stage ("Write placeholder config") {
            steps {
                // Overridden at run time by the rendered file.env.
                writeFile file: "apiserver/${configStoragePath}/.env", text: "# placeholder: the pod mounts the rendered file.env\n"
            }
        }

        stage ("Create Docker Image Names") {
            steps {
                script {
                    webImageName = generateDockerImageName (
                        credentialsId : credentialsId,
                        dockerImageNamePrefix : webImageNamePrefix,
                        repository : repository,
                        projectEnv : projectEnv
                    ).toString()
                    // All five images share one code checkout, so reuse the web image's tag
                    // instead of five vault logins.
                    def uniqueTag = webImageName.split(':')[1]
                    adminImageName  = "${adminImageNamePrefix}:${uniqueTag}".toString()
                    apiImageName    = "${apiImageNamePrefix}:${uniqueTag}".toString()
                    celeryImageName = "${celeryImageNamePrefix}:${uniqueTag}".toString()
                    beatImageName   = "${beatImageNamePrefix}:${uniqueTag}".toString()
                }
            }
        }

        stage ("Build docker image") {
            parallel {
                stage ("Build Web Image") {
                    steps {
                        buildDockerImage (
                            awsRegion : awsRegion,
                            imageName : webImageName,
                            directoryPath : ".",
                            dockerfilePath : "web/Dockerfile.web"
                        )
                    }
                }
                stage ("Build Admin Image") {
                    steps {
                        buildDockerImage (
                            awsRegion : awsRegion,
                            imageName : adminImageName,
                            directoryPath : ".",
                            dockerfilePath : "admin/Dockerfile.admin"
                        )
                    }
                }
                stage ("Build API Image") {
                    steps {
                        buildDockerImage (
                            awsRegion : awsRegion,
                            dockerBuildArgs : dockerBuildLevelArguments,
                            imageName : apiImageName,
                            directoryPath : "apiserver",
                            dockerfilePath : "apiserver/Dockerfile.api"
                        )
                    }
                }
            }
        }

        // Tag the apiserver image into the celery + beat repos
        // (same code image, separate syd ECR repos per service).
        stage ("Tag API image for celery + beat") {
            steps {
                script {
                    def ecrHost = "989674740158.dkr.ecr.${awsRegion}.amazonaws.com"
                    sh """
                        set +x
                        aws ecr get-login-password --region ${awsRegion} | docker login --username AWS --password-stdin ${ecrHost}
                        docker tag ${ecrHost}/${apiImageName} ${ecrHost}/${celeryImageName}
                        docker tag ${ecrHost}/${apiImageName} ${ecrHost}/${beatImageName}
                    """
                }
            }
        }

        stage("Push to registry") {
            parallel {
                stage ("Push Web Image") {
                    steps {
                        pushDockerImage (
                            awsRegion : awsRegion,
                            imageName : webImageName
                        )
                    }
                }
                stage ("Push Admin Image") {
                    steps {
                        pushDockerImage (
                            awsRegion : awsRegion,
                            imageName : adminImageName
                        )
                    }
                }
                stage ("Push API Image") {
                    steps {
                        pushDockerImage (
                            awsRegion : awsRegion,
                            imageName : apiImageName
                        )
                    }
                }
                stage ("Push Celery Image") {
                    steps {
                        pushDockerImage (
                            awsRegion : awsRegion,
                            imageName : celeryImageName
                        )
                    }
                }
                stage ("Push Beat Image") {
                    steps {
                        pushDockerImage (
                            awsRegion : awsRegion,
                            imageName : beatImageName
                        )
                    }
                }
            }
        }

        // One gitops PR per service, one after another: each auto-merges into shipsy-deployments main, and
        // five merging in parallel would race each other.
        stage ("ArgoCD commit") {
            steps {
                script {
                    // "Restart from Stage" skips the stage that sets the image names: never commit an empty/"null" image.
                    def ecrHost = "989674740158.dkr.ecr.${awsRegion}.amazonaws.com"
                    def eksImages = [
                        "plane-frontend"    : webImageName,
                        "plane-admin-panel" : adminImageName,
                        "plane-apiserver"   : apiImageName,
                        "plane-celery"      : celeryImageName,
                        "plane-celery-beat" : beatImageName,
                    ]
                    // Plain for loops, not .each closures: CPS-safe around pipeline steps.
                    for (String app : eksImages.keySet()) {
                        def image = eksImages[app]
                        if (!image || image == "null") { error("${app} image name is empty: restarting from this stage is not supported, run the whole pipeline") }
                    }
                    for (String app : eksImages.keySet()) {
                        argocdCommit(
                            dockerImageUri: "${ecrHost}/${eksImages[app]}".toString(),
                            deploymentYamlPath: "accounts/shipsy-syd/${app}/deployment.yaml",
                            // Not the first image: line, which is the render-config init container.
                            containerName: app,
                            credentialsId: "shipsy-tech-user",
                            autoMerge: true
                        )
                    }
                }
            }
        }
    }
    post {
        always {
            sendSlackMessage (
                messageType: "post",
                slackEnvironment: "prod"
            )
        }
    }
}
